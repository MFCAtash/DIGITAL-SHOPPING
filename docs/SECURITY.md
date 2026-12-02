# سیاست امنیتی و چک لیست استقرار امن

## اصول
1. ** fail-closed**: هر تنظیمی که در محیط تولید ناامن است، باید از بارگذاری settings جلوگیری کند (نمونه: `ConsoleSms`).
2. **کمترین امتیاز**: worker و web تنها به آنچه نیاز دارند دسترسی دارند.
3. **منبع حقیقت سمت سرور**: قیمت، موجودی، مالیات و تخفیف هرگز از کلاینت باور نمیشود.
4. **هیچ PII در لاگ**: شماره موبایل و کد OTP نباید در لاگ، متریک یا خطا بماند.

## چک لیست قبل از استقرار
- [ ] `SECRET_KEY` تصادفی و حداقل ۵۰ کاراکتر.
- [ ] `OTP_SECRET` جدا از `SECRET_KEY` و تصادفی.
- [ ] `SMS_GATEWAY=apps.accounts.sms.HttpSms` و توکن معتبر.
- [ ] `SMS_SEND_INLINE=false` و worker در حال کار.
- [ ] `DEBUG=false`, `ALLOWED_HOSTS`, `CSRF_TRUSTED_ORIGINS`, `CORS_ALLOWED_ORIGINS` دقیقاً تنظیم شدهاند.
- [ ] `python manage.py check --deploy --fail-level WARNING` بدون خطا.
- [ ] `python manage.py migrate --check` و تمام migrationها کامیتاند.
- [ ] migrationها در CI با `makemigrations --check --dry-run` تأییداند.
- [ ] HTTPS + HSTS + هدرهای امنیتی در Caddy فعال.
- [ ] `/admin/` محدود به IP مجاز و ترجیحاً ۲FA.
- [ ] اسکن secret (gitleaks) و وابستگیها (pip-audit / npm audit) سبز؛ تنها مقادیر آزمایشی CI در `.gitleaks.toml` مجازاند.
- [ ] مقادیر واقعی `ALERT_WEBHOOK_URL` / `SLACK_WEBHOOK_URL` / `EMAIL_TO` فقط در محیط اجرا تنظیم شدهاند (`ops/monitoring/README.md`).
- [ ] بکاپ خودکار + تست بازیابی.
- [ ] هشدار (line/pager) برای خطاهای ۵xx و افت پرداخت تنظیم شود.
- [ ] CSP و X-Frame-Options و COOP/CORP در Caddy و Next فعالاند.
- [ ] `/api/v1/metrics` از بیرون Caddy مسدود و با `METRICS_TOKEN` محافظت میشود.
- [ ] تمام نوشتارهای API (جمله سبد مهمان) دارای توکن CSRFاند (`ApiCsrfMiddleware`).
- [ ] محدودیت نرخ `/auth/otp/*` و `/auth/password/*` فعال و لاگ رویدادهای مشکوک جریان دارد.
- [ ] رمز عبور تنها با `set_password()` هش میشود و لینک بازنشانی ≤ ۱۵ دقیقه اعتبار دارد.
- [ ] `python scripts/security_scan.py --root . --git` و `scripts/rotate-secrets.sh` اجرا و نتایج ثبت شدند.

## لایه‌های دفاعی پیاده‌سازی‌شده

### ۱) محدودیت نرخ، اندازه و هم‌زمانی
- نرخ درخواست با scopeهای جدا برای `otp`, `password`, `anon`, `auth` کنترل می‌شود و پاسخ ۴۲۹ هدر `Retry-After` دارد.
- `RequestLimitMiddleware` پیش از رسیدن به view این موارد را رد می‌کند: بدنهٔ بزرگ‌تر از `SECURITY_MAX_REQUEST_BODY_BYTES` (۴۱۳)، پارامتر یا مقدار کوئری بیش از حد (۴۱۴)، JSON نامعتبر/کلید تکراری (۴۰۰)، عمق یا تعداد کلید زیاد (۴۰۰)، و `Content-Type` غیرمجاز برای نوشتن (۴۱۵).
- `ConcurrentRequestMiddleware` سقف درخواست هم‌زمان هر IP را با شمارندهٔ اتمیک کش اعمال می‌کند (۴۲۹ `too_many_concurrent`) و در پایان درخواست شمارنده را آزاد می‌کند.
- محدودیت‌ها در `config/settings/base.py` با متغیرهای محیطی قابل تنظیم‌اند و در تست‌ها غیرفعال/بسیار بالا هستند.

### ۲) مسدودسازی و پاسخ خودکار
- `BlockedIdentifier` منبع حقیقت مسدودسازی برای `ip`, `user`, `phone`, `email` است؛ ردیف‌ها حذف نمی‌شوند و فقط غیرفعال می‌شوند (تاریخچهٔ پاسخ به حادثه).
- `apps/core/blocking.py` مقدارها را نرمال می‌کند (IPv6 فشرده، موبایل ایرانی، ایمیل lowercase) و کش را با کلید نسخه‌دار باطل می‌کند؛ بنابراین تغییر در ادمین حتی با `LocMemCache` فوراً روی همهٔ پروسه‌ها اثر می‌گذارد.
- `record_security_event(..., auto_block=True)` پس از رسیدن به آستانه در پنجرهٔ زمانی، IP یا شناسه را به‌صورت موقت مسدود می‌کند (`SECURITY_AUTO_BLOCK_*`). مسدودسازی خودکار برای IPهای خصوصی به‌طور پیش‌فرض خاموش است تا پشت پروکسی اشتباه رخ ندهد.
- مسدودسازی کاربر (`User.blocked_until`) نشست او را باطل و پاسخ ۴۰۳ `account_blocked` برمی‌گرداند؛ ورود/ثبت‌نام شمارهٔ مسدود با پیام بی‌طرف رد می‌شود.
- ادمین `BlockedIdentifierAdmin` اکشن غیرفعال‌سازی و فرم نرمال‌سازی دارد؛ `SecurityEventAdmin` فقط‌خواندنی است.

### ۳) احراز هویت و نشست
- هش رمز Argon2id است؛ اعتبارسنجی‌ها شامل پیچیدگی، رمزهای رایج/نشت‌یافته و اطلاعات شخصی (شمارهٔ موبایل/نام) هستند.
- OTP با HMAC و `OTP_SECRET`، سقف درخواست به‌ازای شماره، انقضای کوتاه و مصرف یک‌باره؛ چند چالش فعال قبلی تا انقضا معتبر می‌مانند.
- `/auth/otp/verify` علاوه بر توکن CSRF، سیاست قفل موقت پس از تلاش‌های ناموفق دارد.
- تغییر رمز `update_session_auth_hash` را صدا می‌زند تا نشست جاری قطع نشود؛ `/password/set` در صورت وجود رمز قابل استفاده ۴۰۹ می‌دهد.
- `SessionSecurityMiddleware` نشست بی‌فعالیت را پس از `SESSION_IDLE_TIMEOUT` می‌بندد (۴۰۱ `session_expired`) و شناسهٔ نشست را هر `SESSION_ROTATE_SECONDS` می‌چرخاند.
- در تولید کوکی‌ها `__Host-ds_session` و `__Host-ds_csrf` با `Secure`, `HttpOnly`, `SameSite=Lax` هستند.

### ۴) اعتبارسنجی ورودی و خروجی
- `apps/core/sanitize.py` نویسه‌های کنترلی/جهت‌دهی و فاصله‌های اضافی را از متن پروفایل/آدرس و نام فایل حذف می‌کند.
- `apps/core/uploads.py` پسوند، MIME، اندازه و امضای فایل را بررسی می‌کند (برای هر مسیر آپلود آینده).
- خروجی خطاها در `apps/core/views.py` بدون جزئیات داخلی و با `X-Request-ID` است؛ ۴۰۰/۴۰۳/۴۰۴/۵۰۰ سراسری ثبت شده‌اند.
- همهٔ کوئری‌های ORM پارامتری‌اند؛ جست‌وجو با `normalize_fa` و بدون SQL خام انجام می‌شود.

### ۵) SSRF و درخواست‌های خروجی
- `apps/core/outbound.py` فقط `http/https` بدون userinfo می‌پذیرد، هاست‌های محلی/متادیتا را مسدود می‌کند و در صورت نیاز allowlist دارد.
- پیامک و درگاه پرداخت از `safe_urlopen` استفاده می‌کنند؛ در تولید `SECURITY_ALLOW_PRIVATE_OUTBOUND=False` و نبود allowlist باعث خطای صریح می‌شود.

### ۶) هدرهای امنیتی و CSRF
- `SecurityHeadersMiddleware` هدرهای `X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`, `Permissions-Policy`, `Cross-Origin-Opener-Policy` و در مسیرهای نشست `Cache-Control: no-store` را می‌گذارد.
- `ApiCsrfMiddleware` همهٔ نوشتن‌های `/api/` (از جمله سبد مهمان) را با توکن CSRF محافظت می‌کند و شکست را به‌عنوان `csrf_failure` ثبت می‌کند؛ تنها callback پرداخت (خارج از `/api/`) استثناست.
- CSP ادمین/فرانت در Caddy و Next تنظیم می‌شود.

### ۷) حسابرسی و نگهداری
- `SecurityEvent` رویدادهای `login_success`, `login_failed`, `otp_blocked`, `csrf_failure`, `unauthorized`, `rate_limited`, `ip_blocked`, `account_blocked`, `auto_block`, `server_error`، عملیات ادمین و … را با IP، کاربر، مسیر، وضعیت و `request_id` نگه می‌دارد.
- ردیف‌ها در سطح مدل فقط‌افزودنی‌اند؛ حذف فقط با تسک نگهداری `core.security_retention` (روزانه) انجام می‌شود و `SECURITY_EVENT_RETENTION_DAYS` را رعایت می‌کند.
- `AuditLog` موجود برای تغییرات مدل‌های دامنه باقی می‌ماند؛ نوشتن‌های ادمین هم رویداد امنیتی می‌سازند.

## متغیرهای محیطی امنیتی
| متغیر | پیش‌فرض | توضیح |
| --- | --- | --- |
| `SECURITY_MAX_REQUEST_BODY_BYTES` | `1048576` | سقف بدنهٔ درخواست |
| `SECURITY_MAX_QUERY_PARAMS` | `50` | سقف تعداد پارامتر کوئری |
| `SECURITY_MAX_QUERY_VALUE_LENGTH` | `1024` | سقف طول هر مقدار کوئری |
| `SECURITY_MAX_JSON_DEPTH` | `8` | سقف عمق JSON |
| `SECURITY_MAX_JSON_KEYS` | `2000` | سقف تعداد کلید JSON |
| `SECURITY_MAX_CONCURRENT_REQUESTS` | `40` | سقف درخواست هم‌زمان هر IP |
| `SECURITY_CONCURRENT_WINDOW_SECONDS` | `30` | پنجرهٔ شمارندهٔ هم‌زمانی |
| `SECURITY_BLOCKLIST_ENABLED` | `True` | فعال‌بودن بررسی مسدودسازی |
| `SECURITY_BLOCKLIST_CACHE_SECONDS` | `60` | عمر کش مسدودسازی |
| `SECURITY_AUTO_BLOCK_ENABLED` | `True` | مسدودسازی خودکار پس از تکرار خطا |
| `SECURITY_AUTO_BLOCK_THRESHOLD` | `20` | آستانهٔ تعداد خطا |
| `SECURITY_AUTO_BLOCK_WINDOW_SECONDS` | `300` | پنجرهٔ شمارش خطا |
| `SECURITY_AUTO_BLOCK_SECONDS` | `900` | مدت مسدودسازی خودکار |
| `SECURITY_AUTO_BLOCK_PRIVATE_IPS` | `False` | مسدودسازی IP خصوصی (پشت پروکسی خاموش بماند) |
| `SECURITY_EVENT_RETENTION_DAYS` | `30` | نگهداری رویدادهای امنیتی |
| `SESSION_IDLE_TIMEOUT` | `3600` | مهلت بی‌فعالیتی نشست |
| `SESSION_ROTATE_SECONDS` | `1800` | چرخش شناسهٔ نشست |
| `PHONE_BLOCKLIST` | خالی | شماره‌هایی که هرگز ثبت‌نام/بازیابی نکنند |
| `SECURITY_ALLOW_PRIVATE_OUTBOUND` | `False` | اجازهٔ مقصد خروجی خصوصی (فقط توسعه) |
| `SECURITY_OUTBOUND_ALLOWED_HOSTS` | خالی | allowlist هاست مقاصد خروجی |

## پایش و پاسخ به حادثه
- متریک `digital_shopping_security_events_total{event,severity}` در `/api/v1/metrics` منتشر می‌شود؛ هشدارهای `SecurityEventSpike` و `SecurityBlockSpike` در `ops/monitoring/alerts.yml` تعریف شده‌اند.
- گام‌های پاسخ:
  1. در ادمین `SecurityEvent` را بر اساس `event`, `severity`, `ip` و بازهٔ زمانی فیلتر کنید و `request_id` را با لاگ‌ها تطبیق دهید.
  2. در `BlockedIdentifier` منبع حمله را ببینید؛ برای مسدودسازی دستی از اکشن/فرم ادمین استفاده کنید (کش خودکار باطل می‌شود).
  3. در صورت مسدودسازی خودکار نادرست (مثلاً IP مشترک NAT)، ردیف را غیرفعال و آستانه/پنجره را بازبینی کنید.
  4. برای کاربر مسدود، `User.blocked_until` و `blocked_reason` را بررسی و در صورت نیاز از اکشن «رفع مسدودی» استفاده کنید.
  5. اگر رویداد `server_error` تکرار شد، با `request_id` لاگ ساخت‌یافته را ببینید؛ هرگز PII را در تیکت عمومی نگذارید.
- نگهداری خودکار: تسک `core.security_retention` هر روز مسدودسازی‌های منقضی را غیرفعال و رویدادهای قدیمی‌تر از دورهٔ نگهداری را حذف می‌کند.

## گزارش آسیبپذیری
لطفاً جزئیات را به آدرس امنیتی پروژه ارسال کنید. از ثبت عمومی جزئیات قابل بهرهبرداری خودداری شود.
