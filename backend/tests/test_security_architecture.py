"""تست‌های معماری امنیت پایه: مسدودسازی، رویدادها، محدودیت ورودی، نشست، SSRF، آپلود و رمز."""
from __future__ import annotations

import json
import time
from datetime import timedelta

import pytest
from django.conf import settings as dj_settings
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, RequestFactory, override_settings
from django.utils import timezone

from apps.accounts.models import SmsOutbox
from apps.core import metrics, views
from apps.core.audit import purge_old_security_events, record_security_event
from apps.core.blocking import (
    active_block,
    block_identifier,
    block_user,
    clear_block_cache,
    is_blocked,
    normalize_value,
    purge_expired_blocks,
    unblock_identifier,
    unblock_user,
)
from apps.core.models import BlockedIdentifier, SecurityEvent
from apps.core.outbound import OutboundBlocked, validate_outbound_url
from apps.core.sanitize import clean_multiline, clean_text, safe_filename
from apps.core.security import fingerprint
from apps.core.uploads import UploadRejected, validate_upload
from apps.core.validators import BreachedPasswordValidator, ComplexityPasswordValidator, PersonalInfoPasswordValidator
from tests.factories import UserFactory
from tests.helpers import API, jpost

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def _clear_cache():
    cache.clear()
    yield
    cache.clear()


# ---------------------------------------------------------------------------
# نرمال‌سازی و مسدودسازی
# ---------------------------------------------------------------------------


def test_normalize_identifier_values():
    assert normalize_value("ip", "0:0:0:0:0:0:0:1") == "::1"
    assert normalize_value("phone", "+98 912 123 4567") == "09121234567"
    assert normalize_value("phone", "۰۹۱۲۱۲۳۴۵۶۷") == "09121234567"
    assert normalize_value("email", "  Foo@Example.COM ") == "foo@example.com"
    assert normalize_value("user", "42") == "42"
    assert normalize_value("email", "not-an-email") is None
    assert normalize_value("user", "abc") is None
    assert normalize_value("phone", "123") is None


def test_block_unblock_and_cache_invalidation():
    assert not is_blocked("ip", "198.51.100.7")
    row = block_identifier("ip", "198.51.100.7", reason="test", duration_seconds=60)
    assert row is not None and row.is_active and not row.is_permanent
    assert is_blocked("ip", "198.51.100.7")

    # تغییر مستقیم دیتابیس بدون باطل‌کردن کش دیده نمی‌شود؛ clear باید نسخه را عوض کند.
    BlockedIdentifier.objects.filter(pk=row.pk).update(is_active=False)
    assert is_blocked("ip", "198.51.100.7")  # negative cache/positive cache هنوز معتبر است
    clear_block_cache()
    assert not is_blocked("ip", "198.51.100.7")


def test_permanent_block_and_expiry():
    permanent = block_identifier("phone", "09120001111", reason="permanent", permanent=True)
    assert permanent is not None and permanent.is_permanent and permanent.expires_at is None
    assert is_blocked("phone", "09120001111")

    expired = BlockedIdentifier.objects.create(
        kind="email", value="old@example.com", expires_at=timezone.now() - timedelta(seconds=5)
    )
    assert not is_blocked("email", "old@example.com")
    expired.refresh_from_db()
    assert not expired.is_active  # ردیف منقضی خودکار غیرفعال می‌شود
    assert active_block("email", "old@example.com") is None


def test_duplicate_block_keeps_single_active_row():
    first = block_identifier("ip", "203.0.113.9", duration_seconds=30)
    second = block_identifier("ip", "203.0.113.9", duration_seconds=60)
    assert first is not None and second is not None
    rows = BlockedIdentifier.objects.filter(kind="ip", value="203.0.113.9")
    assert rows.count() == 2
    assert rows.filter(is_active=True).count() == 1
    assert is_blocked("ip", "203.0.113.9")
    assert unblock_identifier("ip", "203.0.113.9") == 1
    assert not is_blocked("ip", "203.0.113.9")


def test_block_user_temporary_and_permanent():
    user = UserFactory()
    block_user(user, reason="test", duration_seconds=120)
    user.refresh_from_db()
    assert user.blocked_until is not None and user.is_temporarily_blocked
    assert is_blocked("user", user.pk)

    unblock_user(user)
    user.refresh_from_db()
    assert user.blocked_until is None and user.is_active and not is_blocked("user", user.pk)

    block_user(user, reason="permanent", permanent=True)
    user.refresh_from_db()
    assert not user.is_active
    unblock_user(user)
    user.refresh_from_db()
    assert user.is_active


def test_purge_expired_blocks():
    row = BlockedIdentifier.objects.create(
        kind="ip", value="198.51.100.8", expires_at=timezone.now() - timedelta(seconds=1)
    )
    assert purge_expired_blocks() >= 1
    row.refresh_from_db()
    assert not row.is_active


# ---------------------------------------------------------------------------
# رویداد امنیتی، تشخیص و مسدودسازی خودکار
# ---------------------------------------------------------------------------


@override_settings(
    SECURITY_AUTO_BLOCK_ENABLED=True,
    SECURITY_AUTO_BLOCK_PRIVATE_IPS=True,
    SECURITY_AUTO_BLOCK_THRESHOLD=3,
    SECURITY_AUTO_BLOCK_WINDOW_SECONDS=60,
    SECURITY_AUTO_BLOCK_SECONDS=60,
)
def test_repeated_failures_trigger_auto_block_and_metrics():
    request = RequestFactory().post("/api/v1/auth/otp/verify", REMOTE_ADDR="8.8.8.8")
    request.request_id = "test-request"
    for _ in range(3):
        record_security_event("login_failed", request=request, status_code=401, auto_block=True)

    assert is_blocked("ip", "8.8.8.8")
    assert SecurityEvent.objects.filter(event="login_failed").count() == 3
    assert SecurityEvent.objects.filter(event="auto_block", ip="8.8.8.8").exists()

    rendered = metrics.render()
    assert "digital_shopping_security_events_total" in rendered
    assert 'event="auto_block"' in rendered


def test_security_event_is_append_only_and_retention_removes_old_rows():
    row = SecurityEvent.objects.create(event="x", category=SecurityEvent.Category.REQUEST)
    row.event = "y"
    with pytest.raises(RuntimeError):
        row.save()
    with pytest.raises(RuntimeError):
        row.delete()

    SecurityEvent.objects.filter(pk=row.pk).update(created_at=timezone.now() - timedelta(days=60))
    assert purge_old_security_events(days=30) >= 1
    assert not SecurityEvent.objects.filter(pk=row.pk).exists()


def test_server_error_handler_hides_details_and_records_event():
    request = RequestFactory().get("/api/v1/boom")
    request.request_id = "req-500"
    response = views.server_error(request)
    assert response.status_code == 500
    assert response.headers["X-Request-ID"] == "req-500"
    body = json.loads(response.content)
    assert body["code"] == "server_error" and "boom" not in body["message"]
    assert SecurityEvent.objects.filter(event="server_error", request_id="req-500").exists()


# ---------------------------------------------------------------------------
# محدودیت‌های ورودی و میدل‌ورها
# ---------------------------------------------------------------------------


@override_settings(SECURITY_MAX_REQUEST_BODY_BYTES=1024)
def test_request_body_size_limit():
    payload = json.dumps({"phone": "09121234567", "pad": "x" * 2000})
    response = Client().post(f"{API}/auth/otp/request", data=payload, content_type="application/json")
    assert response.status_code == 413
    assert response.json()["code"] == "payload_too_large"


def test_invalid_and_duplicate_json_are_rejected_before_view():
    bad = Client().post(f"{API}/auth/otp/request", data="{", content_type="application/json")
    assert bad.status_code == 400 and bad.json()["code"] == "invalid_json"

    duplicate = Client().post(
        f"{API}/auth/otp/request",
        data='{"phone":"09121234567","phone":"09121234567"}',
        content_type="application/json",
    )
    assert duplicate.status_code == 400 and duplicate.json()["code"] == "duplicate_keys"


@override_settings(SECURITY_MAX_JSON_DEPTH=2)
def test_deep_json_is_rejected():
    payload = json.dumps({"a": {"b": {"c": {"d": 1}}}})
    response = Client().post(f"{API}/auth/otp/request", data=payload, content_type="application/json")
    assert response.status_code == 400 and response.json()["code"] == "payload_too_deep"


@override_settings(SECURITY_MAX_QUERY_PARAMS=2, SECURITY_MAX_QUERY_VALUE_LENGTH=10)
def test_query_limits():
    too_many = Client().get(f"{API}/catalog/products?a=1&b=2&c=3")
    assert too_many.status_code == 414 and too_many.json()["code"] == "query_too_complex"
    too_long = Client().get(f"{API}/catalog/products?q=12345678901234567")
    assert too_long.status_code == 414 and too_long.json()["code"] == "query_value_too_long"


def test_unsupported_content_type_is_rejected():
    response = Client().post(f"{API}/auth/otp/request", data="phone=09121234567", content_type="text/plain")
    assert response.status_code == 415 and response.json()["code"] == "unsupported_media_type"


@override_settings(SECURITY_MAX_CONCURRENT_REQUESTS=1)
def test_concurrent_request_limit():
    key = f"security:concurrent:{fingerprint('127.0.0.1', dj_settings.SECRET_KEY)}"
    cache.set(key, 1, 30)
    response = Client().get(f"{API}/auth/csrf")
    assert response.status_code == 429 and response.json()["code"] == "too_many_concurrent"


def test_ip_blocklist_returns_json_and_allows_health():
    block_identifier("ip", "127.0.0.1", duration_seconds=60)
    assert Client().get(f"{API}/health").status_code == 200
    blocked = Client().get(f"{API}/auth/csrf")
    assert blocked.status_code == 403 and blocked.json()["code"] == "ip_blocked"
    unblock_identifier("ip", "127.0.0.1")
    assert Client().get(f"{API}/auth/csrf").status_code == 200


def test_security_headers_and_no_store_on_session_paths():
    response = Client().get(f"{API}/auth/csrf")
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert response.headers["X-Frame-Options"] == "DENY"
    assert response.headers["Referrer-Policy"] == "strict-origin-when-cross-origin"
    assert "permissions-policy" in response.headers
    assert response.headers["Cache-Control"] == "no-store"

    admin = Client().get("/admin/login/")
    assert "default-src 'self'" in admin.headers.get("Content-Security-Policy", "")


def test_blocked_user_is_denied_and_logged_out():
    user = UserFactory()
    block_user(user, reason="test", duration_seconds=120)
    client = Client()
    client.force_login(user)
    response = client.get(f"{API}/auth/me")
    assert response.status_code == 403 and response.json()["code"] == "account_blocked"
    assert client.get(f"{API}/auth/me").status_code == 401  # نشست پاک شده است
    unblock_user(user)


def test_idle_session_expires():
    user = UserFactory()
    client = Client()
    client.force_login(user)
    session = client.session
    session["_ds_last_seen"] = time.time() - 7200
    session.save()
    response = client.get(f"{API}/auth/me")
    assert response.status_code == 401 and response.json()["code"] == "session_expired"


def test_unauthorized_requests_are_audited():
    assert Client().get(f"{API}/auth/me").status_code == 401
    assert SecurityEvent.objects.filter(event="unauthorized", path="/api/v1/auth/me").exists()


# ---------------------------------------------------------------------------
# احراز هویت: شمارهٔ مسدود و سیاست رمز
# ---------------------------------------------------------------------------


@override_settings(PHONE_BLOCKLIST=["09121234567"])
def test_reserved_phone_cannot_request_code_or_reset():
    assert jpost(Client(), "/auth/otp/request", {"phone": "09121234567"}).status_code == 422
    assert jpost(Client(), "/auth/password/reset/request", {"phone": "09121234567"}).status_code == 200
    assert not SmsOutbox.objects.filter(kind="reset").exists()


def test_blocked_phone_cannot_request_or_verify_code():
    phone = "09120002222"
    block_identifier("phone", phone, duration_seconds=60)
    request_response = jpost(Client(), "/auth/otp/request", {"phone": phone})
    assert request_response.status_code == 429 and request_response.json()["code"] == "temporarily_unavailable"
    verify_response = jpost(Client(), "/auth/otp/verify", {"phone": phone, "code": "123456"})
    assert verify_response.status_code == 400 and verify_response.json()["code"] == "invalid_code"


def test_password_validators_reject_weak_breached_and_personal_passwords():
    with pytest.raises(ValidationError):
        ComplexityPasswordValidator().validate("alllowercase")
    with pytest.raises(ValidationError):
        ComplexityPasswordValidator().validate("Aa1!aaaaaaaa")  # تکرار
    with pytest.raises(ValidationError):
        ComplexityPasswordValidator().validate("Abcde123!x")  # دنبالهٔ ساده
    with pytest.raises(ValidationError):
        BreachedPasswordValidator().validate("P@ssw0rd123")
    user = UserFactory(phone="09121234567")
    with pytest.raises(ValidationError):
        PersonalInfoPasswordValidator().validate("Aa1!" + user.phone, user)
    ComplexityPasswordValidator().validate("Qwrt9#Lm2$")


# ---------------------------------------------------------------------------
# پاک‌سازی، SSRF و آپلود
# ---------------------------------------------------------------------------


def test_sanitize_text_and_filename():
    assert clean_text("\x00سلام\u202e دنیا\n") == "سلام دنیا"
    assert clean_multiline("خط اول\nخط دوم", max_length=100) == "خط اول\nخط دوم"
    assert len(clean_text("x" * 500, max_length=10)) == 10
    assert safe_filename("../../etc/pass wd.png") == "pass-wd.png"
    assert safe_filename("") == "file"


def test_outbound_url_blocks_ssrf_targets():
    for url in (
        "ftp://example.com/file",
        "http://user:pass@93.184.216.34/",
        "http://127.0.0.1/",
        "http://[::1]/",
        "http://169.254.169.254/latest/meta-data",
        "http://localhost/",
        "http://metadata.google.internal/",
    ):
        with pytest.raises(OutboundBlocked):
            validate_outbound_url(url, allow_private=False)

    assert validate_outbound_url("http://10.0.0.1/", allow_private=True) == "http://10.0.0.1/"
    assert validate_outbound_url("http://93.184.216.34/x", allowed_hosts=["93.184.216.34"])
    with pytest.raises(OutboundBlocked):
        validate_outbound_url("http://93.184.216.34/x", allowed_hosts=["example.com"])


def test_upload_validator_checks_extension_mime_size_and_signature():
    png = b"\x89PNG\r\n\x1a\n" + b"0" * 20
    good = SimpleUploadedFile("photo.png", png, content_type="image/png")
    assert validate_upload(good) == "photo.png"

    with pytest.raises(UploadRejected) as extension:
        validate_upload(SimpleUploadedFile("evil.exe", b"MZ", content_type="application/octet-stream"))
    assert extension.value.code == "upload_extension"

    with pytest.raises(UploadRejected) as signature:
        validate_upload(SimpleUploadedFile("fake.png", b"<script>alert(1)</script>", content_type="image/png"))
    assert signature.value.code == "upload_signature"

    with pytest.raises(UploadRejected) as too_large:
        validate_upload(SimpleUploadedFile("big.png", png, content_type="image/png"), max_bytes=8)
    assert too_large.value.code == "upload_too_large"
