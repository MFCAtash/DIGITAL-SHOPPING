from pathlib import Path

import environ

from config.logging import build_logging, configure_structlog

BASE_DIR = Path(__file__).resolve().parent.parent.parent
env = environ.Env()

SECRET_KEY = env("SECRET_KEY")
DEBUG = env.bool("DEBUG", default=False)
ALLOWED_HOSTS = env.list("ALLOWED_HOSTS", default=[])

INSTALLED_APPS = [
    "corsheaders",
    "procrastinate.contrib.django",  # صف کار روی همان Postgres؛ جدول‌هایش با migrate ساخته می‌شود
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "apps.core",
    "apps.accounts",
    "apps.catalog",
    "apps.pricing",
    "apps.orders",
    "apps.cart",
    "apps.payments",
]

MIDDLEWARE = [
    "apps.core.middleware.RequestIdMiddleware",  # اولین لایه: request_id در همهٔ لاگ‌ها
    "apps.core.middleware.MetricsMiddleware",  # متریک‌های RED برای /metrics (Prometheus)
    "apps.core.middleware.SecurityHeadersMiddleware",  # هدرهای امنیتی در سطح برنامه
    "apps.core.middleware.IpBlocklistMiddleware",  # مسدودسازی IP پیش از ورود به منطق
    "apps.core.middleware.ConcurrentRequestMiddleware",  # سقف درخواست هم‌زمان هر IP
    "apps.core.middleware.RequestLimitMiddleware",  # سقف حجم/عمق/پارامتر ورودی
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "corsheaders.middleware.CorsMiddleware",  # باید پیش از CommonMiddleware باشد
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "apps.core.middleware.ApiCsrfMiddleware",  # CSRF برای تمام نوشتارهای API (جمله سبد مهمان)
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "apps.core.middleware.UserBlockMiddleware",  # قطع دسترسی حساب مسدود (دائمی/موقت)
    "apps.core.middleware.SessionSecurityMiddleware",  # انقضای بی‌کاری و چرخش نشست
    "apps.core.middleware.SecurityAuditMiddleware",  # ثبت 401/403/429 و فعالیت مدیران
    "apps.core.middleware.AdminGuardMiddleware",  # قفل دوم /admin/ در کنار Caddy
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ]
        },
    }
]

# محیطهای محلی/تست میتوانند بدون Postgres بالا بیایند؛ production این متغیر را الزامی میکند.
DATABASE_URL = env("DATABASE_URL", default="")
DATABASES = {"default": env.db("DATABASE_URL", default=f"sqlite:///{BASE_DIR / 'local.sqlite3'}")}
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
AUTH_USER_MODEL = "accounts.User"

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {
        "NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",
        "OPTIONS": {"min_length": env.int("AUTH_PASSWORD_MIN_LENGTH", default=10)},
    },
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
    {"NAME": "apps.core.validators.ComplexityPasswordValidator"},
    {"NAME": "apps.core.validators.BreachedPasswordValidator"},
    {"NAME": "apps.core.validators.PersonalInfoPasswordValidator"},
]
# Argon2id نخست؛ هش‌های قدیمی PBKDF2 هنگام ورود به‌روزرسانی می‌شوند (Django خودکار).
PASSWORD_HASHERS = [
    "django.contrib.auth.hashers.Argon2PasswordHasher",
    "django.contrib.auth.hashers.PBKDF2PasswordHasher",
    "django.contrib.auth.hashers.PBKDF2SHA1PasswordHasher",
    "django.contrib.auth.hashers.ScryptPasswordHasher",
]

LANGUAGE_CODE = "fa"
TIME_ZONE = "Asia/Tehran"
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"

# --- تنظیمات دامنهٔ فروشگاه ---
# نام فروشگاه برای رسید چاپی/اطلاعات عمومی.
STORE_NAME = env("STORE_NAME", default="Digital Shopping")
# برندهایی که تا روشن‌شدن وضعیت حقوقی پنهان می‌مانند (نگاه کنید به README، بخش ریسک‌ها).
HIDDEN_BRANDS = env.list("HIDDEN_BRANDS", default=["Starlink"])
# مدت نگه‌داشتن موجودی برای سفارش پرداخت‌نشده
ORDER_EXPIRY_MINUTES = env.int("ORDER_EXPIRY_MINUTES", default=15)
# مسیر اختیاری کاتالوگ برای import_catalog
CATALOG_JSON = env("CATALOG_JSON", default="")

# قیمت‌هایی که تاریخ بررسی‌شان قدیمی‌تر از این تعداد روز است «قدیمی» حساب می‌شوند
PRICE_STALE_DAYS = env.int("PRICE_STALE_DAYS", default=7)
# عکس بدون مجوز ⇒ آگهی منتشر نمی‌شود (در prod پیش‌فرض روشن است؛ نگاه کنید به prod.py)
REQUIRE_IMAGE_LICENSE = env.bool("REQUIRE_IMAGE_LICENSE", default=False)

# --- CORS: فقط allowlist دقیق دامنه‌های فرانت (هرگز CORS_ALLOW_ALL_ORIGINS) ---
CORS_ALLOWED_ORIGINS = env.list("CORS_ALLOWED_ORIGINS", default=[])
CORS_ALLOW_CREDENTIALS = bool(CORS_ALLOWED_ORIGINS)  # بدون allowlist هیچ اعتباری ارسال نمیشود
CORS_ALLOW_HEADERS = ["accept", "content-type", "x-csrftoken", "authorization", "idempotency-key", "x-request-id"]
CORS_ALLOW_METHODS = ["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"]
CORS_EXPOSE_HEADERS = ["x-request-id"]
CORS_URLS_REGEX = r"^/api/.*$"
CSRF_TRUSTED_ORIGINS = env.list("CSRF_TRUSTED_ORIGINS", default=[])

# --- محدودیت نرخ API (ninja.throttling) ---
# توجه: شمارنده‌ها در کش پیش‌فرض (حافظهٔ هر پروسه) نگه‌داری می‌شوند؛ با ۳ worker حد مؤثر تا ۳ برابر است.
# برای حد دقیق، در مرحلهٔ بعد کش مشترک (Redis یا DatabaseCache) اضافه شود.
# درخواست‌های SSR فرانت از یک IP می‌آیند؛ حد را بالا نگه دارید یا IP کاربر را در X-Forwarded-For منتقل کنید.
API_THROTTLE_ANON = env("API_THROTTLE_ANON", default="300/min")
API_THROTTLE_AUTH = env("API_THROTTLE_AUTH", default="600/min")
# محدودیت اختصاصی مسیرهای حساس احراز هویت (علاوه بر policy داخلی OTP).
AUTH_OTP_THROTTLE = env("AUTH_OTP_THROTTLE", default="12/min")
AUTH_PASSWORD_THROTTLE = env("AUTH_PASSWORD_THROTTLE", default="8/min")
NINJA_NUM_PROXIES = env.int("NUM_PROXIES", default=0)  # پشت Caddy مقدار ۱ (prod)

CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}

# --- کش مشترک (Redis) ---
# در تولید تنظیم کنید تا throttle بین workerها دقیق و کش فاست/لیست مشترک شود.
# اگر REDIS_URL خالی باشد، LocMem (تک‌پروسه) استفاده می‌شود و همه‌چیز بدون Redis کار می‌کند.
REDIS_URL = env("REDIS_URL", default="")
# مسیر فایلی که worker هر دقیقه مینویسد تا healthcheck از زنده بودن صف مطمئن شود.
WORKER_HEARTBEAT_FILE = env("WORKER_HEARTBEAT_FILE", default="/tmp/digital-shopping-worker-heartbeat")
if REDIS_URL:
    CACHES = {
        "default": {
            "BACKEND": "django.core.cache.backends.redis.RedisCache",
            "LOCATION": REDIS_URL,
            "TIMEOUT": 300,
            "KEY_PREFIX": env("CACHE_KEY_PREFIX", default="digital-shopping"),
        }
    }

# --- متریک‌ها ---
# توکن اجباری برای /metrics؛ در prod خالی نگذارید (prod.py بررسی می‌کند).
METRICS_TOKEN = env("METRICS_TOKEN", default="")

# --- لاگ ساختاریافتهٔ JSON (structlog)؛ در dev کنسول خوانا ---
configure_structlog()
LOGGING = build_logging(json_output=True, level=env("LOG_LEVEL", default="INFO"))

# --- احراز هویت و OTP (مرحلهٔ ۲) ---
# کلید HMAC کدهای OTP؛ در prod حتماً جدا از SECRET_KEY و تصادفی تنظیم شود.
OTP_SECRET = env("OTP_SECRET", default=SECRET_KEY)
SMS_GATEWAY = env("SMS_GATEWAY", default="apps.accounts.sms.ConsoleSms")
# آداپتور HTTP عمومی پیامک (\prod). آدرس/توکن از متغیرهای محیطی میآیند، نه از کد.
SMS_HTTP_URL = env("SMS_HTTP_URL", default="")
SMS_HTTP_TOKEN = env("SMS_HTTP_TOKEN", default="")
SMS_HTTP_TIMEOUT = env.float("SMS_HTTP_TIMEOUT", default=5.0)
# true: ارسال پیامک هم‌زمان با درخواست (توسعه/تست بدون worker). prod: false و ارسال با worker.
SMS_SEND_INLINE = env.bool("SMS_SEND_INLINE", default=False)
# آداپتورهای اختیاری اعلانهای ایمیل/پوش (کلاس یا تابع با امضای (user, notification)).
NOTIFICATION_EMAIL_ADAPTER = env("NOTIFICATION_EMAIL_ADAPTER", default="")
NOTIFICATION_PUSH_ADAPTER = env("NOTIFICATION_PUSH_ADAPTER", default="")
DEFAULT_FROM_EMAIL = env("DEFAULT_FROM_EMAIL", default="no-reply@localhost")
# نشست کوکی (HttpOnly، SameSite=Lax) + CSRF؛ توکن CSRF از GET /auth/csrf در JSON می‌آید پس کوکی‌اش HttpOnly می‌ماند.
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
SESSION_COOKIE_AGE = env.int("SESSION_COOKIE_AGE", default=43200)  # ۱۲ ساعت
SESSION_EXPIRE_AT_BROWSER_CLOSE = env.bool("SESSION_EXPIRE_AT_BROWSER_CLOSE", default=False)
SESSION_SAVE_EVERY_REQUEST = True  # تمدید نشست تنها هنگام فعالیت واقعی کاربر
CSRF_COOKIE_HTTPONLY = True
CSRF_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_AGE = env.int("CSRF_COOKIE_AGE", default=43200)
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "strict-origin-when-cross-origin"
X_FRAME_OPTIONS = "DENY"
# لینک بازنشانی رمز حداکثر ۱۵ دقیقه معتبر است (توصیه OWASP).
PASSWORD_RESET_TIMEOUT = env.int("PASSWORD_RESET_TIMEOUT", default=900)
ADMIN_ALLOWED_IPS = env.list("ADMIN_ALLOWED_IPS", default=["127.0.0.1/32", "::1/128"])

# --- سبد و سفارش ---
VAT_PERCENT = env.int("VAT_PERCENT", default=10)  # مالیات ارزش‌افزوده؛ فاکتور رسمی را با حسابدار نهایی کنید
CART_HIGH_VALUE_USD_CENTS = env.int("CART_HIGH_VALUE_USD_CENTS", default=50_000)
CART_HIGH_VALUE_MAX_QTY = env.int("CART_HIGH_VALUE_MAX_QTY", default=2)  # ۲ یا ۳؛ تصمیم کسب‌وکار
CART_DEFAULT_MAX_QTY = env.int("CART_DEFAULT_MAX_QTY", default=10)
CART_RETENTION_DAYS = env.int("CART_RETENTION_DAYS", default=30)
RETURN_WINDOW_DAYS = env.int("RETURN_WINDOW_DAYS", default=7)  # مهلت درخواست مرجوعی

# --- پرداخت ---
PAYMENT_GATEWAY = env("PAYMENT_GATEWAY", default="fake")
# آداپتور HTTP واقعی درگاه (وقتی PAYMENT_GATEWAY=http)
PAYMENT_START_URL = env("PAYMENT_START_URL", default="")
PAYMENT_VERIFY_URL = env("PAYMENT_VERIFY_URL", default="")
# بازپرداخت واقعی درگاه (HttpGateway.refund)؛ خالی ⇒ refund_payment ایمن متوقف میشود.
PAYMENT_REFUND_URL = env("PAYMENT_REFUND_URL", default="")
PAYMENT_API_KEY = env("PAYMENT_API_KEY", default="")
PAYMENT_CALLBACK_SECRET = env("PAYMENT_CALLBACK_SECRET", default="")
PAYMENT_AMOUNT_UNIT = env("PAYMENT_AMOUNT_UNIT", default="toman")
# sandbox: اجازهٔ انتخاب سناریوی درگاه آزمایشی در /pay (فقط توسعه/staging؛ در prod هرگز True نشود)
PAYMENT_SANDBOX = env.bool("PAYMENT_SANDBOX", default=False)
FAKE_GATEWAY_SCENARIO = env("FAKE_GATEWAY_SCENARIO", default="success")
PAYMENT_HOLD_MINUTES = env.int("PAYMENT_HOLD_MINUTES", default=30)  # با شروع پرداخت، مهلت سفارش حداقل تا این مدت تمدید می‌شود
PAYMENT_RETRY_AFTER_SECONDS = env.int("PAYMENT_RETRY_AFTER_SECONDS", default=120)
PUBLIC_BASE_URL = env("PUBLIC_BASE_URL", default="http://localhost:8000")  # برای callback درگاه
FRONTEND_URL = env("FRONTEND_URL", default="http://localhost:3000")  # مقصد بازگشت کاربر پس از پرداخت

# ---------------------------------------------------------------------------
# معماری امنیت پایه (Rate/Block/Input/Session/SSRF/Audit)
# ---------------------------------------------------------------------------
# محدودیت‌های ورودی: پیش‌فرض‌ها سخت‌گیرانه‌اند و با env قابل تنظیم‌اند.
SECURITY_MAX_REQUEST_BODY_BYTES = env.int("SECURITY_MAX_REQUEST_BODY_BYTES", default=1_048_576)  # 1 MiB
SECURITY_MAX_QUERY_PARAMS = env.int("SECURITY_MAX_QUERY_PARAMS", default=50)
SECURITY_MAX_QUERY_VALUE_LENGTH = env.int("SECURITY_MAX_QUERY_VALUE_LENGTH", default=1024)
SECURITY_MAX_JSON_DEPTH = env.int("SECURITY_MAX_JSON_DEPTH", default=8)
SECURITY_MAX_JSON_KEYS = env.int("SECURITY_MAX_JSON_KEYS", default=2000)
SECURITY_MAX_CONCURRENT_REQUESTS = env.int("SECURITY_MAX_CONCURRENT_REQUESTS", default=40)
SECURITY_CONCURRENT_WINDOW_SECONDS = env.int("SECURITY_CONCURRENT_WINDOW_SECONDS", default=30)
SECURITY_MAX_UPLOAD_BYTES = env.int("SECURITY_MAX_UPLOAD_BYTES", default=5 * 1024 * 1024)
SECURITY_ALLOWED_UPLOAD_EXTENSIONS = env.list(
    "SECURITY_ALLOWED_UPLOAD_EXTENSIONS", default=[".jpg", ".jpeg", ".png", ".webp", ".pdf"]
)
SECURITY_ALLOWED_UPLOAD_TYPES = env.list(
    "SECURITY_ALLOWED_UPLOAD_TYPES", default=["image/jpeg", "image/png", "image/webp", "application/pdf"]
)

# Django خودش هم این سقف‌ها را اعمال می‌کند (لایهٔ دوم).
DATA_UPLOAD_MAX_MEMORY_SIZE = SECURITY_MAX_REQUEST_BODY_BYTES
FILE_UPLOAD_MAX_MEMORY_SIZE = SECURITY_MAX_REQUEST_BODY_BYTES
DATA_UPLOAD_MAX_NUMBER_FIELDS = env.int("DATA_UPLOAD_MAX_NUMBER_FIELDS", default=200)
DATA_UPLOAD_MAX_NUMBER_FILES = env.int("DATA_UPLOAD_MAX_NUMBER_FILES", default=5)

# صفحه‌بندی سراسری Ninja (اندپوینت‌ها سقف اختصاصی هم دارند).
NINJA_PAGINATION_PER_PAGE = env.int("NINJA_PAGINATION_PER_PAGE", default=20)
NINJA_MAX_PER_PAGE_SIZE = env.int("NINJA_MAX_PER_PAGE_SIZE", default=100)

# مسدودسازی و تشخیص خودکار.
SECURITY_BLOCKLIST_ENABLED = env.bool("SECURITY_BLOCKLIST_ENABLED", default=True)
SECURITY_BLOCKLIST_CACHE_SECONDS = env.int("SECURITY_BLOCKLIST_CACHE_SECONDS", default=60)
SECURITY_AUTO_BLOCK_ENABLED = env.bool("SECURITY_AUTO_BLOCK_ENABLED", default=True)
SECURITY_AUTO_BLOCK_WINDOW_SECONDS = env.int("SECURITY_AUTO_BLOCK_WINDOW_SECONDS", default=300)
SECURITY_AUTO_BLOCK_THRESHOLD = env.int("SECURITY_AUTO_BLOCK_THRESHOLD", default=20)
SECURITY_AUTO_BLOCK_SECONDS = env.int("SECURITY_AUTO_BLOCK_SECONDS", default=900)
SECURITY_AUTO_BLOCK_PRIVATE_IPS = env.bool("SECURITY_AUTO_BLOCK_PRIVATE_IPS", default=False)
SECURITY_EVENT_RETENTION_DAYS = env.int("SECURITY_EVENT_RETENTION_DAYS", default=30)

# نشست: انقضای بی‌کاری جدا از عمر مطلق کوکی؛ چرخش دوره‌ای شناسه.
SESSION_IDLE_TIMEOUT = env.int("SESSION_IDLE_TIMEOUT", default=3600)
SESSION_ROTATE_SECONDS = env.int("SESSION_ROTATE_SECONDS", default=1800)

# سیاست شماره/رمز.
PHONE_BLOCKLIST = env.list("PHONE_BLOCKLIST", default=[])  # شماره‌هایی که هرگز نباید ثبت‌نام کنند
AUTH_PASSWORD_MIN_LENGTH = env.int("AUTH_PASSWORD_MIN_LENGTH", default=10)
AUTH_PASSWORD_MAX_LENGTH = env.int("AUTH_PASSWORD_MAX_LENGTH", default=128)
BREACHED_PASSWORD_FILE = env("BREACHED_PASSWORD_FILE", default="")

# فراخوان‌های خروجی (SMS/درگاه): پیش‌فرض SSRF بسته است؛ در dev/test باز می‌شود.
SECURITY_ALLOW_PRIVATE_OUTBOUND = env.bool("SECURITY_ALLOW_PRIVATE_OUTBOUND", default=False)
SECURITY_OUTBOUND_ALLOWED_HOSTS = env.list("SECURITY_OUTBOUND_ALLOWED_HOSTS", default=[])
