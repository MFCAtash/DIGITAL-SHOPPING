"""ثبت رویداد امنیتی + تشخیص سوءرفتار و مسدودسازی خودکار.

این ماژول نقطهٔ مشترک «Login Monitoring»، «Failed Request Monitoring»،
«Suspicious Activity Detection» و «Security Alerts» است:
- هر رویداد مهم در جدول `SecurityEvent` و لاگ ساختاریافته ثبت می‌شود.
- شمارندهٔ کش برای هر IP/کاربر، در بازهٔ کوتاه، آستانه را رد کند ⇒ مسدودسازی موقت.
- هیچ PII خامی (شماره، ایمیل، کد) در metadata ذخیره نمی‌شود؛ فقط اثر انگشت و دلیل.
"""
from __future__ import annotations

import ipaddress
from typing import Any

import structlog
from django.conf import settings
from django.core.cache import cache
from django.utils import timezone

from . import metrics
from .blocking import block_identifier, block_user
from .models import SecurityEvent
from .net import client_ip
from .security import fingerprint, log_security

log = structlog.get_logger("security.audit")

# رویدادهایی که در صورت تکرار سریع، مسدودسازی خودکار را فعال می‌کنند.
AUTO_BLOCK_EVENTS = {
    "otp_verify_failed",
    "login_failed",
    "csrf_failure",
    "forbidden",
    "rate_limited",
    "invalid_reset_token",
    "suspicious_request",
}
SEVERITY = {
    "login_success": SecurityEvent.Severity.INFO,
    "admin_action": SecurityEvent.Severity.INFO,
    "password_changed": SecurityEvent.Severity.INFO,
    "otp_verify_failed": SecurityEvent.Severity.WARNING,
    "login_failed": SecurityEvent.Severity.WARNING,
    "csrf_failure": SecurityEvent.Severity.WARNING,
    "rate_limited": SecurityEvent.Severity.WARNING,
    "forbidden": SecurityEvent.Severity.WARNING,
    "invalid_reset_token": SecurityEvent.Severity.WARNING,
    "suspicious_request": SecurityEvent.Severity.WARNING,
    "auto_block": SecurityEvent.Severity.ERROR,
    "blocked_request": SecurityEvent.Severity.WARNING,
    "server_error": SecurityEvent.Severity.ERROR,
}


def _safe_json(value: Any, *, depth: int = 0) -> Any:
    """تبدیل امن به JSON با محدودیت عمق/طول؛ هرگز استثنا نمی‌دهد."""
    if depth > 4:
        return "…"
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, str):
        return value[:300]
    if isinstance(value, dict):
        return {str(k)[:60]: _safe_json(v, depth=depth + 1) for k, v in list(value.items())[:40]}
    if isinstance(value, (list, tuple, set)):
        return [_safe_json(v, depth=depth + 1) for v in list(value)[:40]]
    return str(value)[:300]


def _request_ip(request) -> str | None:
    if request is None:
        return None
    return client_ip(request.META, getattr(settings, "NINJA_NUM_PROXIES", 0))


def _request_user(request, explicit_user):
    if explicit_user is not None:
        return explicit_user if getattr(explicit_user, "pk", None) else None
    user = getattr(request, "user", None) if request is not None else None
    return user if getattr(user, "pk", None) else None


def _store_event(
    *,
    event: str,
    category: str,
    severity: str,
    ip: str | None,
    user,
    path: str,
    method: str,
    status_code: int | None,
    request_id: str,
    metadata: dict,
) -> SecurityEvent | None:
    try:
        row = SecurityEvent.objects.create(
            event=event[:80],
            category=category if category in SecurityEvent.Category.values else SecurityEvent.Category.REQUEST,
            severity=severity if severity in SecurityEvent.Severity.values else SecurityEvent.Severity.WARNING,
            ip=ip,
            user=user,
            path=path[:255],
            method=method[:8],
            status_code=status_code,
            request_id=request_id[:64],
            metadata=_safe_json(metadata),
        )
    except Exception:  # noqa: BLE001 — ثبت رویداد هرگز نباید مسیر اصلی را بشکند
        log.exception("security_event_store_failed", event=event)
        return None
    metrics.inc("digital_shopping_security_events_total", event=event[:60], severity=severity)
    return row


def _is_private_ip(ip: str) -> bool:
    try:
        address = ipaddress.ip_address(ip)
    except ValueError:
        return True
    return address.is_private or address.is_loopback or address.is_link_local or address.is_reserved


def _bump(key: str, window: int) -> int:
    """شمارندهٔ اتمیک در کش؛ در نبود incr به get/set برمی‌گردد."""
    try:
        cache.add(key, 0, window)
        return int(cache.incr(key))
    except ValueError:
        cache.set(key, 1, window)
        return 1
    except Exception:  # noqa: BLE001
        return 0


def _auto_block(*, event: str, ip: str | None, user, request) -> None:
    if not getattr(settings, "SECURITY_AUTO_BLOCK_ENABLED", True):
        return
    if event not in AUTO_BLOCK_EVENTS:
        return
    window = max(30, int(getattr(settings, "SECURITY_AUTO_BLOCK_WINDOW_SECONDS", 300)))
    threshold = max(2, int(getattr(settings, "SECURITY_AUTO_BLOCK_THRESHOLD", 20)))
    duration = max(60, int(getattr(settings, "SECURITY_AUTO_BLOCK_SECONDS", 900)))
    allow_private = bool(getattr(settings, "SECURITY_AUTO_BLOCK_PRIVATE_IPS", False))

    if ip and (allow_private or not _is_private_ip(ip)):
        count = _bump(f"security:fail:ip:{fingerprint(ip, settings.SECRET_KEY)}", window)
        if count >= threshold:
            block_identifier("ip", ip, reason=f"auto:{event}", duration_seconds=duration)
            _store_event(
                event="auto_block",
                category=SecurityEvent.Category.BLOCK,
                severity=SecurityEvent.Severity.ERROR,
                ip=ip,
                user=user,
                path=getattr(request, "path", "") if request else "",
                method=getattr(request, "method", "") if request else "",
                status_code=429,
                request_id=getattr(request, "request_id", "") if request else "",
                metadata={"trigger": event, "kind": "ip", "count": count, "duration_seconds": duration},
            )
            cache.delete(f"security:fail:ip:{fingerprint(ip, settings.SECRET_KEY)}")

    if user is not None and getattr(user, "pk", None):
        count = _bump(f"security:fail:user:{fingerprint(str(user.pk), settings.SECRET_KEY)}", window)
        if count >= threshold:
            block_user(user, reason=f"auto:{event}", duration_seconds=duration)
            _store_event(
                event="auto_block",
                category=SecurityEvent.Category.BLOCK,
                severity=SecurityEvent.Severity.ERROR,
                ip=ip,
                user=user,
                path=getattr(request, "path", "") if request else "",
                method=getattr(request, "method", "") if request else "",
                status_code=429,
                request_id=getattr(request, "request_id", "") if request else "",
                metadata={"trigger": event, "kind": "user", "count": count, "duration_seconds": duration},
            )
            cache.delete(f"security:fail:user:{fingerprint(str(user.pk), settings.SECRET_KEY)}")


def record_security_event(
    event: str,
    *,
    category: str = SecurityEvent.Category.REQUEST,
    severity: str | None = None,
    request=None,
    user=None,
    ip: str | None = None,
    status_code: int | None = None,
    auto_block: bool = True,
    **metadata: Any,
) -> SecurityEvent | None:
    """ثبت یک رویداد امنیتی. برای جریان‌های عادی (login_success، admin_action) `auto_block=False` بدهید."""
    severity = severity or SEVERITY.get(event, SecurityEvent.Severity.WARNING)
    ip = ip or _request_ip(request)
    user = _request_user(request, user)
    request_id = getattr(request, "request_id", "") if request is not None else ""
    path = getattr(request, "path", "") if request is not None else ""
    method = getattr(request, "method", "") if request is not None else ""
    log_security(event, request, severity=severity, status=status_code, **metadata)
    row = _store_event(
        event=event,
        category=category,
        severity=severity,
        ip=ip,
        user=user,
        path=path,
        method=method,
        status_code=status_code,
        request_id=request_id,
        metadata=metadata,
    )
    if auto_block and event in AUTO_BLOCK_EVENTS:
        _auto_block(event=event, ip=ip, user=user, request=request)
    return row


def purge_old_security_events(*, days: int | None = None, batch: int = 5000) -> int:
    """حذف رویدادهای قدیمی (فقط برای نگهداری؛ خود مدل delete را ممنوع کرده است)."""
    from datetime import timedelta

    days = days if days is not None else int(getattr(settings, "SECURITY_EVENT_RETENTION_DAYS", 30))
    cutoff = timezone.now() - timedelta(days=max(1, days))
    ids = list(SecurityEvent.objects.filter(created_at__lt=cutoff).values_list("pk", flat=True)[: max(1, batch)])
    if not ids:
        return 0
    # حذف دسته‌ای نگهداری است و متد delete مدل را صدا نمی‌زند؛ بنابراین ممنوعیت ویرایش/حذف دستی حفظ می‌شود.
    return SecurityEvent.objects.filter(pk__in=ids).delete()[0]
