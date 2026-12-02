"""اعتبارسنجی رمز عبور: پیچیدگی، رمزهای افشاشده و اطلاعات شخصی.

Django اعتبارسنج‌های پایه (طول، رمزهای رایج، شباهت) را دارد؛ این ماژول سه لایهٔ دیگر
اضافه می‌کند تا سیاست رمز عبور در سطح «پایهٔ امنیتی» کامل شود:
- `ComplexityPasswordValidator`: حداقل سه دستهٔ نویسه + سقف طول + ضدتکرار/دنباله
- `BreachedPasswordValidator`: فهرست داخلی رمزهای افشاشده + فایل اختیاری
- `PersonalInfoPasswordValidator`: شماره/نام کاربر نباید در رمز باشد
"""
from __future__ import annotations

import re
from pathlib import Path

from django.conf import settings
from django.core.exceptions import ValidationError

# فهرست کوچک و پرتکرار از رمزهای افشاشده (بدون وابستگی شبکه/سرویس خارجی).
# مدیر می‌تواند فهرست بزرگ‌تر را با BREACHED_PASSWORD_FILE اضافه کند.
COMMON_PASSWORDS = frozenset(
    {
        "password", "password1", "password123", "passw0rd", "p@ssword", "p@ssw0rd",
        "123456", "1234567", "12345678", "123456789", "1234567890", "12345", "111111", "000000",
        "qwerty", "qwerty123", "qwertyuiop", "abc123", "abcd1234", "letmein", "welcome",
        "admin", "admin123", "administrator", "root", "toor", "iloveyou", "monkey", "dragon",
        "sunshine", "princess", "football", "baseball", "master", "superman", "batman",
        "trustno1", "shadow", "michael", "jennifer", "hunter2", "secret", "changeme",
        "1q2w3e4r", "1qaz2wsx", "zaq12wsx", "asdfgh", "asdfghjkl", "qazwsx", "qwe123",
        "iran123", "iran1234", "tehran", "mehdi", "hossein", "reza", "ali123", "ali1234",
        "1234abcd", "welcome1", "welcome123", "starwars", "whatever", "freedom", "hello123",
    }
)
_LEET = str.maketrans({"0": "o", "3": "e", "4": "a", "5": "s", "7": "t", "@": "a", "$": "s"})
_SYMBOLS_ONLY = str.maketrans({"@": "a", "$": "s"})
_NON_ALPHA = re.compile(r"[^a-z]+")
_TRAILING_DIGITS = re.compile(r"\d+$")
_SEQUENCES = ("abcdefghijklmnopqrstuvwxyz", "0123456789", "qwertyuiop", "asdfghjkl", "zxcvbnm")


def _file_terms() -> set[str]:
    path = getattr(settings, "BREACHED_PASSWORD_FILE", "")
    if not path:
        return set()
    try:
        text = Path(path).read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return set()
    return {line.strip().lower() for line in text.splitlines() if line.strip() and not line.startswith("#")}


def _is_common(password: str) -> bool:
    lower = password.lower()
    if lower in COMMON_PASSWORDS or lower in _file_terms():
        return True
    # دو نرمال‌سازی: حذف ارقام انتهایی سپس تبدیل leet (P@ssw0rd123 → password) و
    # تبدیل کامل leet (p4ssw0rd → password). هر دو برای پوشش سبک‌های رایج لازم‌اند.
    base = _TRAILING_DIGITS.sub("", lower)
    candidates = {
        _NON_ALPHA.sub("", base.translate(_SYMBOLS_ONLY)),
        _NON_ALPHA.sub("", base.translate(_LEET)),
    }
    terms = COMMON_PASSWORDS | _file_terms()
    return any(len(core) >= 6 and core in terms for core in candidates)


def _has_repetition(password: str, run: int = 4) -> bool:
    return any(password[i : i + run] == password[i] * run for i in range(0, max(0, len(password) - run + 1)))


def _has_sequence(password: str, run: int = 5) -> bool:
    lower = password.lower()
    for seq in _SEQUENCES:
        for i in range(0, max(0, len(seq) - run + 1)):
            chunk = seq[i : i + run]
            if chunk in lower or chunk[::-1] in lower:
                return True
    return False


class ComplexityPasswordValidator:
    """حداقل ۱۰ و حداکثر ۱۲۸ نویسه، سه دسته از چهار دسته، بدون تکرار/دنبالهٔ آشکار."""

    def validate(self, password: str, user=None) -> None:
        password = password or ""
        minimum = int(getattr(settings, "AUTH_PASSWORD_MIN_LENGTH", 10))
        maximum = int(getattr(settings, "AUTH_PASSWORD_MAX_LENGTH", 128))
        if len(password) < minimum:
            raise ValidationError(f"رمز عبور باید حداقل {minimum} نویسه باشد.", code="password_too_short")
        if len(password) > maximum:
            raise ValidationError(f"رمز عبور نباید بیش از {maximum} نویسه باشد.", code="password_too_long")
        if any(ord(ch) < 32 or ord(ch) == 127 for ch in password):
            raise ValidationError("رمز عبور نباید کاراکتر کنترلی داشته باشد.", code="password_control_chars")
        classes = sum(
            bool(re.search(pattern, password))
            for pattern in (r"[a-z]", r"[A-Z]", r"\d", r"[^A-Za-z0-9]")
        )
        if classes < 3:
            raise ValidationError(
                "رمز عبور باید حداقل سه دسته از حروف کوچک، بزرگ، رقم و نماد را داشته باشد.",
                code="password_too_simple",
            )
        if _has_repetition(password):
            raise ValidationError("رمز عبور نباید چهار نویسهٔ یکسان پشت‌سرهم داشته باشد.", code="password_repeated")
        if _has_sequence(password):
            raise ValidationError("رمز عبور نباید دنبالهٔ ساده (مثل 12345 یا abcde) داشته باشد.", code="password_sequence")


class BreachedPasswordValidator:
    """رمز نباید در فهرست رمزهای افشاشده/رایج باشد (کاملاً محلی، بدون ارسال رمز به بیرون)."""

    def validate(self, password: str, user=None) -> None:
        if _is_common(password or ""):
            raise ValidationError("این رمز در فهرست رمزهای افشاشده/رایج است؛ رمز دیگری انتخاب کنید.", code="password_breached")


class PersonalInfoPasswordValidator:
    """شمارهٔ موبایل، نام یا بخش‌های معنادار آن نباید داخل رمز باشد."""

    def validate(self, password: str, user=None) -> None:
        if user is None:
            return
        lower = (password or "").lower()
        phone = str(getattr(user, "phone", "") or "")
        digits = re.sub(r"\D", "", phone)
        candidates = {phone, digits, digits[-4:] if len(digits) >= 4 else ""}
        name = str(getattr(user, "name", "") or "")
        candidates |= {part.lower() for part in re.split(r"\s+", name) if len(part) >= 3}
        if any(c and len(c) >= 4 and c.lower() in lower for c in candidates):
            raise ValidationError("رمز عبور نباید شامل شمارهٔ موبایل یا نام شما باشد.", code="password_personal_info")
