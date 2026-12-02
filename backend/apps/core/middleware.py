"""شناسهٔ درخواست، لاگ ساختاریافته، مسدودسازی، محدودیت پیلود و نشست."""
from __future__ import annotations

import json
import time

import structlog
from django.conf import settings
from django.contrib.auth import logout
from django.http import HttpResponse, HttpResponseForbidden, HttpResponseRedirect, JsonResponse
from django.middleware.csrf import CsrfViewMiddleware
from django.utils import timezone

from .audit import record_security_event
from .blocking import is_blocked
from .models import BlockedIdentifier, SecurityEvent
from .net import client_ip
from .request_id import sanitize_request_id
from .security import fingerprint, ip_allowed, log_security

log = structlog.get_logger("request")
QUIET_PATHS = {"/api/v1/health"}  # healthcheck داکر هر ۳۰ ثانیه؛ در سطح debug

class RequestIdMiddleware:
    """request_id را از X-Request-ID (در صورت امن‌بودن) یا تازه می‌سازد، به همهٔ لاگ‌های درخواست می‌چسباند
    و در هدر پاسخ برمی‌گرداند. فقط مسیر (بدون query string) لاگ می‌شود تا داده‌های شخصی به لاگ نرسد."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        rid = sanitize_request_id(request.headers.get("X-Request-ID"))
        structlog.contextvars.clear_contextvars()
        structlog.contextvars.bind_contextvars(request_id=rid)
        request.request_id = rid
        started = time.perf_counter()
        status = 500
        try:
            response = self.get_response(request)
            status = response.status_code
            response["X-Request-ID"] = rid
            return response
        finally:
            emit = log.debug if request.path in QUIET_PATHS and status < 500 else log.info
            emit("request", method=request.method, path=request.path, status=status, duration_ms=round((time.perf_counter() - started) * 1000, 1))
            structlog.contextvars.clear_contextvars()


class MetricsMiddleware:
    """متریک‌های RED (Rate/Errors/Duration) برای Prometheus؛ بدون وابستگی خارجی.

    مسیرها نرمال‌سازی می‌شوند (`/orders/123` → `/orders/{id}`) تا کاردینالیتی کنترل شود.
    مسیرهای health و metrics شمرده نمی‌شوند تا سری زمانی با نویز پر نشود.
    """

    SKIP = {"/metrics", "/api/v1/health"}

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        from . import metrics

        if request.path in self.SKIP:
            return self.get_response(request)
        labels = {"method": request.method, "path": metrics.normalize_path(request.path)}
        metrics.in_progress("digital_shopping_http_in_progress", **labels)
        started = time.perf_counter()
        status = 500
        try:
            response = self.get_response(request)
            status = response.status_code
            return response
        finally:
            elapsed = time.perf_counter() - started
            metrics.progress_done("digital_shopping_http_in_progress", **labels)
            metrics.inc("digital_shopping_http_requests_total", status=str(status), **labels)
            metrics.observe("digital_shopping_http_request_duration_seconds", elapsed, **labels)


class ApiCsrfMiddleware:
    """Django-Ninja تمام viewها را `csrf_exempt` میکند و CSRF فقط برای ورود نشستی میسنجد.

    این لایه برای **تمام** متدهای تغییردهندهٔ `/api/` (از جمله سبد مهمان) بررسی CSRF اعمال
    میکند، مگر مسیرهای صریحاً معاف (OTP و بازنشانی رمز که قبل از ورود کاربر فراخوانده میشوند).
    """

    SAFE = {"GET", "HEAD", "OPTIONS", "TRACE"}
    EXEMPT = {
        "/api/v1/auth/otp/request",
        "/api/v1/auth/password/reset/request",
        "/api/v1/auth/password/reset/confirm",
    }

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.method in self.SAFE or not request.path.startswith("/api/") or request.path in self.EXEMPT:
            return self.get_response(request)
        # Django test client با enforce_csrf_checks=False پرچم `_dont_enforce_csrf_checks` را میگذارد.
        checker = CsrfViewMiddleware(lambda r: None)

        def dummy_view(req):
            return None

        dummy_view.csrf_exempt = False
        response = checker.process_view(request, dummy_view, (), {})
        if response is not None:
            record_security_event(
                "csrf_failure",
                category=SecurityEvent.Category.AUTH,
                request=request,
                status_code=403,
                auto_block=True,
            )
            return JsonResponse({"code": "csrf_failed", "message": "توکن امنیتی معتبر نیست."}, status=403)
        return self.get_response(request)


class AdminGuardMiddleware:
    """قفل دوم برای `/admin/` در کنار IP-allowlist سیاست Caddy (defense in depth)."""

    PREFIX = "/admin/"

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.path.startswith(self.PREFIX):
            ip = client_ip(request.META, settings.NINJA_NUM_PROXIES)
            cidrs = getattr(settings, "ADMIN_ALLOWED_IPS", [])
            if cidrs and not ip_allowed(ip, cidrs):
                log_security("admin_ip_denied", request, ip=ip)
                return JsonResponse({"code": "forbidden", "message": "دسترسی مجاز نیست."}, status=403)
            user = getattr(request, "user", None)
            if user is not None and user.is_authenticated and not user.is_staff:
                log_security("admin_staff_denied", request)
                return JsonResponse({"code": "forbidden", "message": "دسترسی مجاز نیست."}, status=403)
        return self.get_response(request)


class SecurityAuditMiddleware:
    """نظارت بر پاسخ‌های مشکوک و ثبت فعالیت نوشتاری مدیران (بدون query string/PII)."""

    SKIP_PREFIXES = ("/static/", "/media/")

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        status = response.status_code
        path = request.path
        if path.startswith(self.SKIP_PREFIXES):
            return response

        if status in {401, 403, 429, 413, 414, 415} and path.startswith("/api/"):
            event = {
                401: "unauthorized",
                403: "forbidden",
                429: "rate_limited",
                413: "payload_too_large",
                414: "query_too_long",
                415: "unsupported_media_type",
            }[status]
            record_security_event(
                event,
                category=SecurityEvent.Category.REQUEST,
                request=request,
                status_code=status,
                auto_block=status in {401, 403, 429, 413, 414, 415},
            )
        elif path.startswith("/admin/") and request.method not in {"GET", "HEAD", "OPTIONS", "TRACE"} and status < 400:
            record_security_event(
                "admin_action",
                category=SecurityEvent.Category.ADMIN,
                severity=SecurityEvent.Severity.INFO,
                request=request,
                status_code=status,
                auto_block=False,
            )
        return response


class SecurityHeadersMiddleware:
    """هدرهای امنیتی Defense-in-Depth در سطح Django (Caddy هم دارد؛ توسعه/آزمون هم پوشش می‌گیرد)."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        response.setdefault("X-Content-Type-Options", "nosniff")
        response.setdefault("X-Frame-Options", "DENY")
        response.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=(), payment=(), usb=()")
        response.setdefault("Cross-Origin-Opener-Policy", "same-origin")
        response.setdefault("Cross-Origin-Resource-Policy", "same-origin")
        if request.path.startswith("/admin/"):
            response.setdefault(
                "Content-Security-Policy",
                "default-src 'self'; base-uri 'self'; object-src 'none'; frame-ancestors 'none'; "
                "form-action 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:;",
            )
        # پاسخ‌های حاوی دادهٔ نشست/سبد/سفارش نباید در کش میانی بمانند.
        if request.path.startswith(("/api/v1/auth/", "/api/v1/cart", "/api/v1/orders", "/api/v1/addresses", "/api/v1/notifications")):
            response.setdefault("Cache-Control", "no-store")
            response.setdefault("Pragma", "no-cache")
        return response


def _json_or_text(request, status: int, code: str, message: str, *, headers: dict[str, str] | None = None):
    if request.path.startswith("/api/"):
        response = JsonResponse({"code": code, "message": message}, status=status)
    else:
        response = HttpResponse(message, status=status, content_type="text/plain; charset=utf-8")
    for key, value in (headers or {}).items():
        response[key] = value
    return response


class IpBlocklistMiddleware:
    """مسدودسازی IP پیش از ورود به منطق برنامه (ارزان‌ترین لایه)."""

    SKIP = {"/api/v1/health"}

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.path in self.SKIP:
            return self.get_response(request)
        ip = client_ip(request.META, getattr(settings, "NINJA_NUM_PROXIES", 0))
        if ip and is_blocked(BlockedIdentifier.Kind.IP, ip):
            record_security_event(
                "blocked_request",
                category=SecurityEvent.Category.BLOCK,
                request=request,
                ip=ip,
                status_code=403,
                auto_block=False,
            )
            return _json_or_text(request, 403, "ip_blocked", "دسترسی از این نشانی مجاز نیست.")
        return self.get_response(request)


class RequestLimitMiddleware:
    """سقف حجم بدنه، تعداد/طول پارامترهای query و ساختار JSON (عمق/کلید تکراری)."""

    SAFE = {"GET", "HEAD", "OPTIONS", "TRACE"}
    CONTENT_TYPES_OK = ("application/json", "application/x-www-form-urlencoded", "multipart/form-data")

    def __init__(self, get_response):
        self.get_response = get_response

    def _reject(self, request, status: int, code: str, message: str, *, headers=None):
        record_security_event(
            "suspicious_request",
            category=SecurityEvent.Category.INPUT,
            request=request,
            status_code=status,
            reason=code,
        )
        return _json_or_text(request, status, code, message, headers=headers)

    def _check_json(self, request) -> tuple[int, str, str] | None:
        try:
            body = request.body
        except Exception:  # noqa: BLE001
            return 400, "invalid_body", "بدنهٔ درخواست قابل خواندن نیست."
        if not body:
            return None
        duplicates = False

        def hook(pairs):
            nonlocal duplicates
            keys = [key for key, _ in pairs]
            if len(keys) != len(set(keys)):
                duplicates = True
            return dict(pairs)

        try:
            data = json.loads(body.decode(request.encoding or "utf-8"), object_pairs_hook=hook)
        except (UnicodeDecodeError, json.JSONDecodeError):
            return 400, "invalid_json", "بدنهٔ JSON نامعتبر است."
        if duplicates:
            return 400, "duplicate_keys", "کلید تکراری در JSON مجاز نیست."
        max_depth = max(1, int(getattr(settings, "SECURITY_MAX_JSON_DEPTH", 8)))
        max_nodes = max(10, int(getattr(settings, "SECURITY_MAX_JSON_KEYS", 2000)))
        nodes = 0
        stack = [(data, 1)]
        while stack:
            node, depth = stack.pop()
            nodes += 1
            if nodes > max_nodes:
                return 400, "payload_too_complex", "ساختار درخواست بیش از حد پیچیده است."
            if isinstance(node, dict):
                if depth > max_depth:
                    return 400, "payload_too_deep", "عمق ساختار درخواست بیش از حد مجاز است."
                stack.extend((value, depth + 1) for value in node.values())
            elif isinstance(node, list):
                if depth > max_depth:
                    return 400, "payload_too_deep", "عمق ساختار درخواست بیش از حد مجاز است."
                stack.extend((value, depth + 1) for value in node)
        return None

    def __call__(self, request):
        if request.path.startswith(("/static/", "/media/")):
            return self.get_response(request)
        max_body = max(1024, int(getattr(settings, "SECURITY_MAX_REQUEST_BODY_BYTES", 1024 * 1024)))
        content_length = request.META.get("CONTENT_LENGTH") or ""
        try:
            length = int(content_length) if content_length else 0
        except ValueError:
            return self._reject(request, 400, "invalid_content_length", "طول بدنه نامعتبر است.")
        if length > max_body:
            return self._reject(
                request, 413, "payload_too_large", "حجم درخواست بیش از حد مجاز است.", headers={"Connection": "close"}
            )
        if request.method not in self.SAFE and not length and request.META.get("HTTP_TRANSFER_ENCODING", "").lower() == "chunked":
            try:
                if len(request.body) > max_body:
                    return self._reject(request, 413, "payload_too_large", "حجم درخواست بیش از حد مجاز است.")
            except Exception:  # noqa: BLE001
                return self._reject(request, 400, "invalid_body", "بدنهٔ درخواست قابل خواندن نیست.")

        max_params = max(1, int(getattr(settings, "SECURITY_MAX_QUERY_PARAMS", 50)))
        max_value = max(16, int(getattr(settings, "SECURITY_MAX_QUERY_VALUE_LENGTH", 1024)))
        try:
            query = request.GET
            if len(query) > max_params:
                return self._reject(request, 414, "query_too_complex", "تعداد پارامترهای درخواست بیش از حد مجاز است.")
            for key, values in query.lists():
                if len(key) > 128 or any(len(value) > max_value for value in values):
                    return self._reject(request, 414, "query_value_too_long", "طول پارامترهای درخواست بیش از حد مجاز است.")
        except Exception:  # noqa: BLE001
            return self._reject(request, 400, "invalid_query", "پارامترهای درخواست نامعتبر است.")

        if request.path.startswith("/api/") and request.method not in self.SAFE:
            content_type = (request.content_type or "").lower()
            if content_type and not content_type.startswith(self.CONTENT_TYPES_OK):
                return self._reject(
                    request, 415, "unsupported_media_type", "نوع محتوای درخواست پشتیبانی نمی‌شود."
                )
            if content_type.startswith("application/json"):
                problem = self._check_json(request)
                if problem:
                    return self._reject(request, *problem)
        return self.get_response(request)


class ConcurrentRequestMiddleware:
    """سقف درخواست‌های هم‌زمان هر IP (محافظت از اشباع worker/DB)."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if not request.path.startswith("/api/"):
            return self.get_response(request)
        limit = int(getattr(settings, "SECURITY_MAX_CONCURRENT_REQUESTS", 40))
        if limit <= 0:
            return self.get_response(request)
        from django.core.cache import cache

        ip = client_ip(request.META, getattr(settings, "NINJA_NUM_PROXIES", 0)) or "unknown"
        key = f"security:concurrent:{fingerprint(ip, settings.SECRET_KEY)}"
        window = max(5, int(getattr(settings, "SECURITY_CONCURRENT_WINDOW_SECONDS", 30)))
        try:
            cache.add(key, 0, window)
            current = int(cache.incr(key))
        except ValueError:
            current = int(cache.get(key) or 0) + 1
            cache.set(key, current, window)
        except Exception:  # noqa: BLE001 — قطعی کش نباید دسترس‌پذیری را بکشد
            current = 0
        if current > limit:
            try:
                cache.decr(key)
            except Exception:  # noqa: BLE001
                pass
            record_security_event(
                "rate_limited",
                category=SecurityEvent.Category.REQUEST,
                request=request,
                status_code=429,
                reason="concurrent",
                auto_block=False,
            )
            return _json_or_text(
                request, 429, "too_many_concurrent", "درخواست‌های هم‌زمان زیاد است؛ کمی بعد تلاش کنید.",
                headers={"Retry-After": "1"},
            )
        try:
            return self.get_response(request)
        finally:
            try:
                cache.decr(key)
            except Exception:  # noqa: BLE001
                pass


class UserBlockMiddleware:
    """قطع دسترسی کاربر مسدود (دائمی با is_active=False یا موقت با blocked_until/فهرست مسدودی)."""

    def __init__(self, get_response):
        self.get_response = get_response

    def _deny(self, request, code: str):
        if request.path.startswith("/api/"):
            return _json_or_text(request, 403, code, "دسترسی این حساب مجاز نیست.")
        return HttpResponseForbidden("دسترسی این حساب مجاز نیست.", content_type="text/plain; charset=utf-8")

    def __call__(self, request):
        user = getattr(request, "user", None)
        if user is None or not getattr(user, "is_authenticated", False):
            return self.get_response(request)
        now = timezone.now()
        reason_code = None
        if not user.is_active:
            reason_code = "account_disabled"
        elif getattr(user, "blocked_until", None) and user.blocked_until > now:
            reason_code = "account_blocked"
        elif getattr(user, "blocked_until", None) and user.blocked_until <= now:
            user.blocked_until, user.blocked_reason = None, ""
            user.save(update_fields=["blocked_until", "blocked_reason"])
        if reason_code is None and is_blocked("user", user.pk):
            reason_code = "account_blocked"
        if reason_code:
            record_security_event(
                "blocked_request",
                category=SecurityEvent.Category.BLOCK,
                request=request,
                user=user,
                status_code=403,
                reason=reason_code,
                auto_block=False,
            )
            logout(request)
            return self._deny(request, reason_code)
        return self.get_response(request)


class SessionSecurityMiddleware:
    """انقضای بی‌کاری نشست، چرخش دوره‌ای شناسهٔ نشست و خروج امن."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        user = getattr(request, "user", None)
        if user is None or not getattr(user, "is_authenticated", False):
            return self.get_response(request)
        now = time.time()
        idle = int(getattr(settings, "SESSION_IDLE_TIMEOUT", 3600))
        last = request.session.get("_ds_last_seen")
        if idle > 0 and last is not None and now - float(last) > idle:
            record_security_event(
                "session_expired",
                category=SecurityEvent.Category.AUTH,
                severity=SecurityEvent.Severity.INFO,
                request=request,
                user=user,
                status_code=401,
                auto_block=False,
            )
            logout(request)
            if request.path.startswith("/api/"):
                return _json_or_text(request, 401, "session_expired", "نشست منقضی شده است؛ دوباره وارد شوید.")
            return HttpResponseRedirect(f"{settings.FRONTEND_URL.rstrip('/')}/login?reason=idle")
        # نوشتن در نشست در هر درخواست، یک write دیتابیس اضافه می‌کند؛ فقط هر ۶۰ ثانیه تازه می‌شود.
        if last is None or now - float(last) > 60:
            request.session["_ds_last_seen"] = now
        rotate = int(getattr(settings, "SESSION_ROTATE_SECONDS", 1800))
        started = request.session.get("_ds_started")
        if started is None:
            request.session["_ds_started"] = now
        elif rotate > 0 and now - float(started) > rotate:
            request.session.cycle_key()
            request.session["_ds_started"] = now
            request.session["_ds_last_seen"] = now
        return self.get_response(request)
