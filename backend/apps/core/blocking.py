"""مسدودسازی IP/کاربر/شماره/ایمیل با کش و پاک‌سازی خودکار موارد منقضی.

قواعد:
- مقدار هر شناسه پیش از ذخیره/جست‌وجو نرمال می‌شود (IP متعارف، موبایل 09xxxxxxxxx، ایمیل lowercase).
- «فعال» یعنی `is_active=True` و (اگر `expires_at` دارد) مهلت نگذشته باشد.
- کش برای جلوگیری از کوئری در هر درخواست است؛ هر تغییر از پنل ادمین کش را باطل می‌کند.
- کلید کش هش مقدار است تا PII در کلید کش (و ابزارهای پایش) دیده نشود.
"""
from __future__ import annotations

import hashlib
import ipaddress
from datetime import timedelta

import structlog
from django.conf import settings
from django.core.cache import cache
from django.db import IntegrityError, transaction
from django.utils import timezone

from .models import BlockedIdentifier

log = structlog.get_logger("security.blocking")
CACHE_PREFIX = "security:block"
CACHE_VERSION_KEY = "security:block:version"


def _cache_version() -> str:
    """نسخهٔ کش؛ با هر تغییر گروهی عوض می‌شود تا کلیدهای کهنه بی‌اثر شوند."""
    try:
        return str(cache.get(CACHE_VERSION_KEY) or "0")
    except Exception:  # noqa: BLE001 — قطعی کش نباید منطق مسدودسازی را بشکند
        return "0"


def normalize_value(kind: str, value: object) -> str | None:
    """مقدار متعارف یا None اگر ورودی نامعتبر باشد (fail-safe: نامعتبر مسدود نمی‌شود)."""
    raw = str(value or "").strip()
    if not raw:
        return None
    try:
        if kind == BlockedIdentifier.Kind.IP:
            return str(ipaddress.ip_address(raw))
        if kind == BlockedIdentifier.Kind.PHONE:
            from apps.core.persian import normalize_phone

            return normalize_phone(raw)
        if kind == BlockedIdentifier.Kind.EMAIL:
            candidate = raw.lower()
            # اعتبارسنجی حداقلی؛ از کتابخانهٔ سنگین استفاده نمی‌کنیم.
            local, _, domain = candidate.partition("@")
            if not local or not domain or "." not in domain or len(candidate) > 254:
                return None
            return candidate
        if kind == BlockedIdentifier.Kind.USER:
            return str(int(raw)) if raw.isdigit() else None
    except (TypeError, ValueError):
        return None
    return raw


def _cache_key(kind: str, value: str) -> str:
    digest = hashlib.sha256(f"{kind}:{value}".encode()).hexdigest()[:40]
    return f"{CACHE_PREFIX}:{_cache_version()}:{kind}:{digest}"


def clear_block_cache(kind: str | None = None, value: object | None = None) -> None:
    """باطل‌کردن کش مسدودسازی.

    با `kind` و `value` فقط همان کلید حذف می‌شود؛ بدون آن‌ها نسخهٔ کش عوض می‌شود تا
    همهٔ کلیدهای فعلی (شامل negative cache) بی‌اثر شوند. هیچ‌گاه استثنا نمی‌دهد.
    """
    try:
        if kind and value is not None:
            normalized = normalize_value(kind, value)
            if normalized is not None:
                cache.delete(_cache_key(kind, normalized))
            return
        cache.add(CACHE_VERSION_KEY, 0, None)
        cache.incr(CACHE_VERSION_KEY)
    except Exception:  # noqa: BLE001
        log.warning("block_cache_clear_failed", kind=kind)


def active_block(kind: str, value: object, *, now=None) -> BlockedIdentifier | None:
    """ردیف فعال را برمی‌گرداند؛ ردیف منقضی را غیرفعال می‌کند و None می‌دهد."""
    normalized = normalize_value(kind, value)
    if normalized is None:
        return None
    now = now or timezone.now()
    row = (
        BlockedIdentifier.objects.filter(kind=kind, value=normalized, is_active=True)
        .order_by("-created_at", "-id")
        .first()
    )
    if row is None:
        return None
    if row.expires_at and row.expires_at <= now:
        # ردیف کهنه: غیرفعال شود تا unique partial constraint آزاد شود.
        BlockedIdentifier.objects.filter(pk=row.pk, is_active=True).update(is_active=False)
        cache.delete(_cache_key(kind, normalized))
        return None
    return row


def is_blocked(kind: str, value: object, *, use_cache: bool = True) -> bool:
    """آیا این شناسه همین حالا مسدود است؟ خطای دیتابیس ⇒ False (fail-open برای دسترس‌پذیری)."""
    if not getattr(settings, "SECURITY_BLOCKLIST_ENABLED", True):
        return False
    normalized = normalize_value(kind, value)
    if normalized is None:
        return False
    key = _cache_key(kind, normalized)
    if use_cache:
        cached = cache.get(key)
        if cached is not None:
            return bool(cached)
    try:
        row = active_block(kind, normalized)
    except Exception:  # noqa: BLE001 — قطعی دیتابیس نباید همهٔ کاربران را قفل کند
        log.warning("blocklist_lookup_failed", kind=kind)
        return False
    if row is None:
        if use_cache:
            cache.set(key, False, 20)
        return False
    if use_cache:
        ttl = int(getattr(settings, "SECURITY_BLOCKLIST_CACHE_SECONDS", 60))
        if row.expires_at:
            remaining = max(1, int((row.expires_at - timezone.now()).total_seconds()))
            ttl = min(ttl, remaining)
        cache.set(key, True, max(1, ttl))
    return True


def block_identifier(
    kind: str,
    value: object,
    *,
    reason: str = "",
    duration_seconds: int | None = None,
    permanent: bool = False,
    created_by=None,
) -> BlockedIdentifier | None:
    """مسدودسازی (یا تمدید) یک شناسه. ورودی نامعتبر ⇒ None.

    `permanent=True` ⇒ بدون انقضا. در غیر این صورت `duration_seconds` یا پیش‌فرض تنظیمات.
    اگر مسدودسازی فعال قبلی وجود داشته باشد، غیرفعال و ردیف تازه ثبت می‌شود تا تاریخچه حفظ شود.
    """
    normalized = normalize_value(kind, value)
    if normalized is None:
        return None
    now = timezone.now()
    if not permanent:
        seconds = duration_seconds if duration_seconds is not None else int(getattr(settings, "SECURITY_AUTO_BLOCK_SECONDS", 900))
        seconds = max(1, min(int(seconds), 10 * 365 * 24 * 3600))
        expires_at = now + timedelta(seconds=seconds)
    else:
        expires_at = None
    with transaction.atomic():
        BlockedIdentifier.objects.filter(kind=kind, value=normalized, is_active=True).update(is_active=False)
        try:
            row = BlockedIdentifier.objects.create(
                kind=kind,
                value=normalized,
                reason=reason[:255],
                is_permanent=bool(permanent),
                expires_at=expires_at,
                created_by=created_by if getattr(created_by, "pk", None) else None,
            )
        except IntegrityError:
            # مسابقهٔ هم‌زمان: ردیف فعالی که همین حالا ساخته شده را تمدید می‌کنیم.
            row = BlockedIdentifier.objects.filter(kind=kind, value=normalized, is_active=True).first()
            if row is None:
                raise
            row.reason = reason[:255]
            row.is_permanent = bool(permanent)
            row.expires_at = expires_at
            row.created_by = created_by if getattr(created_by, "pk", None) else None
            row.save(update_fields=["reason", "is_permanent", "expires_at", "created_by", "updated_at"])
    ttl = int(getattr(settings, "SECURITY_BLOCKLIST_CACHE_SECONDS", 60))
    if expires_at:
        ttl = min(ttl, max(1, int((expires_at - now).total_seconds())))
    cache.set(_cache_key(kind, normalized), True, max(1, ttl))
    log.warning(
        "identifier_blocked",
        kind=kind,
        permanent=bool(permanent),
        expires_at=expires_at.isoformat() if expires_at else None,
        reason=reason[:80],
    )
    return row


def unblock_identifier(kind: str, value: object) -> int:
    """رفع مسدودی همهٔ ردیف‌های فعال. تعداد ردیف‌های تغییرکرده را برمی‌گرداند."""
    normalized = normalize_value(kind, value)
    if normalized is None:
        return 0
    updated = BlockedIdentifier.objects.filter(kind=kind, value=normalized, is_active=True).update(is_active=False)
    cache.delete(_cache_key(kind, normalized))
    if updated:
        log.info("identifier_unblocked", kind=kind, count=updated)
    return updated


def block_user(user, *, reason: str = "", duration_seconds: int | None = None, permanent: bool = False):
    """مسدودسازی کاربر هم در فهرست مسدودسازی و هم (برای مسدودسازی دائمی) با `is_active=False`."""
    if getattr(user, "pk", None) is None:
        return None
    row = block_identifier("user", user.pk, reason=reason, duration_seconds=duration_seconds, permanent=permanent)
    if permanent and user.is_active:
        user.is_active = False
        user.save(update_fields=["is_active"])
    elif not permanent and duration_seconds:
        user.blocked_until = timezone.now() + timedelta(seconds=max(1, int(duration_seconds)))
        user.blocked_reason = reason[:200]
        user.save(update_fields=["blocked_until", "blocked_reason"])
    return row


def unblock_user(user) -> int:
    if getattr(user, "pk", None) is None:
        return 0
    changed = unblock_identifier("user", user.pk)
    fields = []
    if not user.is_active:
        user.is_active = True
        fields.append("is_active")
    if user.blocked_until or user.blocked_reason:
        user.blocked_until, user.blocked_reason = None, ""
        fields += ["blocked_until", "blocked_reason"]
    if fields:
        user.save(update_fields=fields)
    return changed


def purge_expired_blocks(*, batch: int = 1000) -> int:
    """ردیف‌های منقضی را غیرفعال می‌کند (برای task دوره‌ای)."""
    now = timezone.now()
    ids = list(
        BlockedIdentifier.objects.filter(is_active=True, expires_at__isnull=False, expires_at__lte=now)
        .order_by("expires_at")
        .values_list("pk", flat=True)[: max(1, batch)]
    )
    if not ids:
        return 0
    rows = list(BlockedIdentifier.objects.filter(pk__in=ids))
    changed = BlockedIdentifier.objects.filter(pk__in=ids, is_active=True).update(is_active=False)
    for row in rows:
        cache.delete(_cache_key(row.kind, row.value))
    return changed
