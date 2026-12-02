"""هندلرهای خطای سراسری: هیچ جزئیات داخلی/stack trace به کلاینت نمی‌رسد.

برای `/api/` پاسخ JSON با قالب یکدست `{code, message}` و برای بقیهٔ مسیرها یک صفحهٔ
متنی کوتاه برمی‌گردد. `request_id` برای پیگیری پشتیبانی در هدر است (نه در بدنه).
"""
from __future__ import annotations

import structlog
from django.http import HttpResponse, JsonResponse

from .audit import record_security_event
from .models import SecurityEvent

log = structlog.get_logger("errors")


def _wants_json(request) -> bool:
    return request.path.startswith("/api/") or "application/json" in (request.headers.get("Accept") or "")


def _json(request, status: int, code: str, message: str) -> JsonResponse:
    response = JsonResponse({"code": code, "message": message}, status=status)
    rid = getattr(request, "request_id", "")
    if rid:
        response["X-Request-ID"] = rid
    response["Cache-Control"] = "no-store"
    return response


def bad_request(request, exception=None):
    if _wants_json(request):
        return _json(request, 400, "bad_request", "درخواست نامعتبر است.")
    return HttpResponse("درخواست نامعتبر است.", status=400, content_type="text/plain; charset=utf-8")


def permission_denied(request, exception=None):
    if _wants_json(request):
        return _json(request, 403, "forbidden", "دسترسی مجاز نیست.")
    return HttpResponse("دسترسی مجاز نیست.", status=403, content_type="text/plain; charset=utf-8")


def page_not_found(request, exception=None):
    if request.path.startswith("/api/"):
        return _json(request, 404, "not_found", "مسیر مورد نظر پیدا نشد.")
    return HttpResponse("صفحه پیدا نشد.", status=404, content_type="text/plain; charset=utf-8")


def server_error(request):
    """هرگز متن استثنا را برنمی‌گرداند؛ فقط لاگ امن با request_id."""
    try:
        record_security_event(
            "server_error",
            category=SecurityEvent.Category.INFRA,
            severity=SecurityEvent.Severity.ERROR,
            request=request,
            status_code=500,
            auto_block=False,
        )
    except Exception:  # noqa: BLE001
        log.exception("server_error_handler_failed")
    if _wants_json(request):
        return _json(request, 500, "server_error", "خطای داخلی سرور؛ بعداً تلاش کنید.")
    return HttpResponse("خطای داخلی سرور.", status=500, content_type="text/plain; charset=utf-8")
