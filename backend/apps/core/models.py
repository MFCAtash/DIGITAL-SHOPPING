from django.conf import settings
from django.db import models
from django.utils import timezone


class AuditLog(models.Model):
    """لاگ حسابرسی فقط‌افزودنی: تغییر قیمت، موجودی، نرخ ارز، وضعیت سفارش و ..."""

    actor = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    action = models.CharField(max_length=80, db_index=True)
    object_type = models.CharField(max_length=60)
    object_id = models.CharField(max_length=64)
    before = models.JSONField(null=True, blank=True)
    after = models.JSONField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at", "-id"]

    def save(self, *args, **kwargs):
        if self.pk:
            raise RuntimeError("AuditLog قابل ویرایش نیست")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise RuntimeError("AuditLog قابل حذف نیست")

    @classmethod
    def record(cls, actor, action: str, object_type: str, object_id, before=None, after=None) -> "AuditLog":
        actor = actor if getattr(actor, "pk", None) else None
        return cls.objects.create(actor=actor, action=action, object_type=object_type, object_id=str(object_id), before=before, after=after)


class Notification(models.Model):
    """اعلان رخدادمحور (پیام داخل سایت/پوش/ایمیل). ارسال واقعی توسط worker انجام میشود."""

    class Channel(models.TextChoices):
        IN_APP = "in_app", "داخل سایت"
        PUSH = "push", "پوش"
        EMAIL = "email", "ایمیل"
        SMS = "sms", "پیامک"

    class Status(models.TextChoices):
        PENDING = "pending", "در انتظار"
        SENT = "sent", "ارسال شده"
        FAILED = "failed", "ناموفق"

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="notifications")
    channel = models.CharField(max_length=12, choices=Channel.choices, default=Channel.IN_APP)
    event = models.CharField(max_length=80, db_index=True)
    title = models.CharField(max_length=200)
    body = models.TextField(blank=True)
    payload = models.JSONField(default=dict, blank=True)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.PENDING, db_index=True)
    read_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [models.Index(fields=["user", "read_at"])]


class BlockedIdentifier(models.Model):
    """فهرست مسدودسازی (IP، کاربر، شمارهٔ موبایل، ایمیل).

    یک ردیف فقط تا زمانی «فعال» است که `is_active=True` باشد و (در صورت داشتن `expires_at`)
    مهلتش نگذشته باشد. مسدودسازی دائمی با `is_permanent=True` و `expires_at=None` مشخص می‌شود.
    ورودی‌ها پیش از ذخیره نرمال می‌شوند تا `0912...` و `+98912...` یک ردیف باشند.
    """

    class Kind(models.TextChoices):
        IP = "ip", "آدرس IP"
        USER = "user", "کاربر"
        PHONE = "phone", "شمارهٔ موبایل"
        EMAIL = "email", "ایمیل"

    kind = models.CharField(max_length=10, choices=Kind.choices, db_index=True)
    value = models.CharField(max_length=255, db_index=True)
    reason = models.CharField(max_length=255, blank=True)
    is_permanent = models.BooleanField(default=False)
    expires_at = models.DateTimeField(null=True, blank=True, db_index=True)
    is_active = models.BooleanField(default=True, db_index=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [
            models.Index(fields=["kind", "value", "is_active"]),
            models.Index(fields=["is_active", "expires_at"]),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["kind", "value"],
                condition=models.Q(is_active=True),
                name="core_blocked_identifier_unique_active",
            )
        ]

    def __str__(self) -> str:
        return f"{self.get_kind_display()}: {self.value}"

    @property
    def is_expired(self) -> bool:
        return bool(self.expires_at and self.expires_at <= timezone.now())

    @property
    def is_effective(self) -> bool:
        return self.is_active and not self.is_expired


class SecurityEvent(models.Model):
    """رویداد امنیتی فقط‌افزودنی برای نظارت، تشخیص سوءرفتار و حسابرسی.

    هیچ PII خامی در `metadata` نوشته نمی‌شود؛ فقط اثر انگشت، دلیل و شناسهٔ داخلی.
    این جدول برای «لاگ حسابرسی تغییر داده» نیست؛ آن وظیفهٔ `AuditLog` است.
    """

    class Severity(models.TextChoices):
        INFO = "info", "اطلاع"
        WARNING = "warning", "هشدار"
        ERROR = "error", "خطا"
        CRITICAL = "critical", "بحرانی"

    class Category(models.TextChoices):
        AUTH = "auth", "احراز هویت"
        REQUEST = "request", "درخواست"
        INPUT = "input", "ورودی"
        BLOCK = "block", "مسدودسازی"
        ADMIN = "admin", "مدیریت"
        INFRA = "infra", "زیرساخت"

    category = models.CharField(max_length=10, choices=Category.choices, default=Category.REQUEST, db_index=True)
    event = models.CharField(max_length=80, db_index=True)
    severity = models.CharField(max_length=10, choices=Severity.choices, default=Severity.WARNING, db_index=True)
    ip = models.GenericIPAddressField(null=True, blank=True, db_index=True)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="security_events"
    )
    path = models.CharField(max_length=255, blank=True)
    method = models.CharField(max_length=8, blank=True)
    status_code = models.PositiveSmallIntegerField(null=True, blank=True)
    request_id = models.CharField(max_length=64, blank=True)
    metadata = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [
            models.Index(fields=["event", "-created_at"]),
            models.Index(fields=["ip", "-created_at"]),
            models.Index(fields=["severity", "-created_at"]),
        ]

    def __str__(self) -> str:
        return f"{self.event} @ {self.created_at:%Y-%m-%d %H:%M:%S}"

    def save(self, *args, **kwargs):
        if self.pk:
            raise RuntimeError("SecurityEvent قابل ویرایش نیست")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise RuntimeError("SecurityEvent قابل حذف نیست")
