"""کارهای دورهای core: ارسال اعلانهای خارج از سایت و ضربان قلب worker.

این ماژول توسط procrastinate.contrib.django بهصورت خودکار کشف میشود (مانند tasks.py سایر اپها).
"""
from __future__ import annotations

from pathlib import Path

from django.conf import settings
from procrastinate.contrib.django import app

from .blocking import purge_expired_blocks
from .notifications import dispatch_pending_notifications


@app.periodic(cron="* * * * *")
@app.task(name="core.notification_dispatch", queueing_lock="core.notification_dispatch")
def dispatch_notifications_task(timestamp: int) -> dict:
    """هر دقیقه اعلانهای pending پیامک/ایمیل/پوش را ارسال میکند؛ اعلان in-app دستخوش نمیشود."""
    return dispatch_pending_notifications()


@app.periodic(cron="* * * * *")
@app.task(name="core.worker_heartbeat", queueing_lock="core.worker_heartbeat")
def worker_heartbeat_task(timestamp: int) -> str:
    """ردیفی مینویسد تا healthcheck worker در compose بفهمد صف کار زنده است."""
    path = Path(settings.WORKER_HEARTBEAT_FILE)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(str(timestamp), encoding="utf-8")
    from .metrics import worker_heartbeat
    worker_heartbeat()  # همان heartbeat از طریق /metrics هم دیده شود
    return str(path)


@app.periodic(cron="43 3 * * *")
@app.task(name="core.security_retention", queueing_lock="core.security_retention")
def security_retention_task(timestamp: int) -> dict:
    """نگهداری دادهٔ امنیتی: غیرفعال‌سازی مسدودسازی‌های منقضی و حذف رویدادهای قدیمی."""
    from .audit import purge_old_security_events

    expired = purge_expired_blocks(batch=2000)
    removed = purge_old_security_events(batch=5000)
    return {"blocks_expired": expired, "events_removed": removed}
