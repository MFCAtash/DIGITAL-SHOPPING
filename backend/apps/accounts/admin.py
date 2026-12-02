from django.contrib import admin, messages

from apps.core.audit import record_security_event
from apps.core.blocking import block_user, unblock_user
from apps.core.models import SecurityEvent

from .models import Address, OtpChallenge, SmsOutbox, User


@admin.register(User)
class UserAdmin(admin.ModelAdmin):
    list_display = ("phone", "name", "is_active", "is_staff", "blocked_until", "date_joined")
    search_fields = ("phone", "name")
    list_filter = ("is_active", "is_staff")
    readonly_fields = ("blocked_until", "blocked_reason", "last_login", "date_joined")
    fields = (
        "phone", "name", "is_active", "is_staff", "is_superuser", "groups", "user_permissions",
        "blocked_until", "blocked_reason", "last_login", "date_joined",
    )
    actions = ("block_one_hour", "block_one_day", "block_permanent", "unblock_selected")

    def _apply_block(self, request, queryset, *, seconds: int | None, permanent: bool):
        count = 0
        for user in queryset:
            if user.pk == getattr(request.user, "pk", None):
                self.message_user(request, "حساب خودتان را نمی‌توانید مسدود کنید.", level=messages.WARNING)
                continue
            block_user(user, reason=f"admin:{request.user.pk}", duration_seconds=seconds, permanent=permanent)
            record_security_event(
                "admin_block_user",
                category=SecurityEvent.Category.ADMIN,
                severity=SecurityEvent.Severity.INFO,
                request=request,
                user=user,
                auto_block=False,
                permanent=permanent,
                seconds=seconds,
            )
            count += 1
        self.message_user(request, f"{count} حساب مسدود شد.", level=messages.SUCCESS)

    @admin.action(description="مسدودسازی موقت ۱ ساعت")
    def block_one_hour(self, request, queryset):
        self._apply_block(request, queryset, seconds=3600, permanent=False)

    @admin.action(description="مسدودسازی موقت ۲۴ ساعت")
    def block_one_day(self, request, queryset):
        self._apply_block(request, queryset, seconds=86400, permanent=False)

    @admin.action(description="مسدودسازی دائمی")
    def block_permanent(self, request, queryset):
        self._apply_block(request, queryset, seconds=None, permanent=True)

    @admin.action(description="رفع مسدودی حساب‌های انتخاب‌شده")
    def unblock_selected(self, request, queryset):
        count = 0
        for user in queryset:
            unblock_user(user)
            record_security_event(
                "admin_unblock_user",
                category=SecurityEvent.Category.ADMIN,
                severity=SecurityEvent.Severity.INFO,
                request=request,
                user=user,
                auto_block=False,
            )
            count += 1
        self.message_user(request, f"مسدودی {count} حساب برداشته شد.", level=messages.SUCCESS)


@admin.register(Address)
class AddressAdmin(admin.ModelAdmin):
    list_display = ("user", "receiver_name", "province", "city", "postal_code", "is_default")
    search_fields = ("user__phone", "receiver_name", "postal_code")
    list_filter = ("province", "is_default")
    raw_id_fields = ("user",)


class _ReadOnly(admin.ModelAdmin):
    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False


@admin.register(OtpChallenge)
class OtpChallengeAdmin(_ReadOnly):
    """فقط مشاهده؛ code_hash نمایش داده نمی‌شود."""

    list_display = ("phone", "created_at", "expires_at", "attempts", "consumed_at", "ip")
    exclude = ("code_hash",)
    search_fields = ("phone",)


@admin.register(SmsOutbox)
class SmsOutboxAdmin(_ReadOnly):
    """متن پیامک (حاوی کد) نمایش داده نمی‌شود و پس از ارسال از دیتابیس هم پاک است."""

    list_display = ("phone", "kind", "status", "attempts", "next_attempt_at", "last_error")
    list_filter = ("status", "kind")
    exclude = ("text",)
