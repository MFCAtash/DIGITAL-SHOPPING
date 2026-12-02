from datetime import timedelta

from django import forms
from django.conf import settings
from django.contrib import admin, messages
from django.utils import timezone

from .blocking import clear_block_cache, normalize_value, unblock_identifier
from .models import AuditLog, BlockedIdentifier, Notification, SecurityEvent


@admin.register(AuditLog)
class AuditLogAdmin(admin.ModelAdmin):
    list_display = ("created_at", "actor", "action", "object_type", "object_id")
    list_filter = ("action", "object_type")
    search_fields = ("object_id", "action")
    readonly_fields = [f.name for f in AuditLog._meta.fields]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Notification)
class NotificationAdmin(admin.ModelAdmin):
    list_display = ("created_at", "user", "channel", "event", "title", "status", "read_at")
    list_filter = ("channel", "status", "event")
    search_fields = ("user__phone", "title", "event")
    readonly_fields = ("created_at",)


class BlockedIdentifierForm(forms.ModelForm):
    """نرمال‌سازی و اعتبارسنجی شناسه پیش از ذخیره؛ از ردیف‌های تکراری/بی‌اثر جلوگیری می‌کند."""

    class Meta:
        model = BlockedIdentifier
        fields = ("kind", "value", "reason", "is_permanent", "expires_at", "is_active")

    def clean(self):
        data = super().clean()
        kind = data.get("kind")
        value = data.get("value")
        if kind and value not in (None, ""):
            normalized = normalize_value(kind, value)
            if normalized is None:
                self.add_error("value", "مقدار برای این نوع شناسه معتبر نیست.")
            else:
                data["value"] = normalized
        if data.get("is_permanent"):
            data["expires_at"] = None
        elif not data.get("expires_at"):
            # ردیف غیردائمی بدون انقضا بی‌معناست؛ پیش‌فرض امن (مدت مسدودسازی خودکار).
            seconds = int(getattr(settings, "SECURITY_AUTO_BLOCK_SECONDS", 900))
            data["expires_at"] = timezone.now() + timedelta(seconds=max(1, seconds))
        return data


@admin.register(BlockedIdentifier)
class BlockedIdentifierAdmin(admin.ModelAdmin):
    """مدیریت فهرست مسدودسازی؛ هر تغییر کش را باطل می‌کند تا فوراً اعمال شود."""

    form = BlockedIdentifierForm
    list_display = (
        "created_at", "kind", "value", "reason", "is_active", "is_permanent", "expires_at", "created_by",
    )
    list_filter = ("kind", "is_active", "is_permanent")
    search_fields = ("value", "reason")
    readonly_fields = ("created_at", "updated_at")
    actions = ("deactivate_selected",)

    def save_model(self, request, obj, form, change):
        if not obj.created_by_id:
            obj.created_by = request.user
        super().save_model(request, obj, form, change)
        clear_block_cache()

    def delete_model(self, request, obj):
        clear_block_cache(kind=obj.kind, value=obj.value)
        super().delete_model(request, obj)

    @admin.action(description="رفع مسدودی موارد انتخاب‌شده")
    def deactivate_selected(self, request, queryset):
        count = 0
        for row in queryset.filter(is_active=True):
            count += unblock_identifier(row.kind, row.value)
        self.message_user(request, f"{count} مورد رفع مسدودی شد.", level=messages.SUCCESS)
        clear_block_cache()

    def has_delete_permission(self, request, obj=None):
        # ردیف‌ها حذف نمی‌شوند؛ غیرفعال می‌شوند تا تاریخچه حفظ شود.
        return False


@admin.register(SecurityEvent)
class SecurityEventAdmin(admin.ModelAdmin):
    """رویدادهای امنیتی فقط‌خواندنی؛ برای پاسخ به حادثه و بررسی سوءرفتار."""

    list_display = ("created_at", "severity", "category", "event", "ip", "user", "status_code", "path")
    list_filter = ("severity", "category", "event")
    search_fields = ("event", "path", "request_id", "ip", "user__phone")
    date_hierarchy = "created_at"
    readonly_fields = [f.name for f in SecurityEvent._meta.fields]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
