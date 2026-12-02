"""پاک‌سازی ورودی متنی در سمت سرور (بدون HTML-escape؛ خروجی JSON توسط React escape می‌شود).

- حذف کاراکترهای کنترلی (به‌جز newline/tab در متن‌های چندخطی)
- حذف NUL و نویسه‌های جهت‌دهی نامرئی که برای حملهٔ نمایشی استفاده می‌شوند
- نرمال‌سازی Unicode (NFKC) و فاصله‌های تکراری
- سقف طول برای جلوگیری از مصرف حافظه/پیلود غیرعادی
"""
from __future__ import annotations

import re
import unicodedata

# کاراکترهای کنترلی C0/C1 به‌جز \n \r \t
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]")
# جهت‌دهی/نامرئی‌های پرخطر (RLO/LRO/PDF/ZWJ...) برای متن‌های کاربر
_BIDI = re.compile(r"[\u202a-\u202e\u2066-\u2069\u200b\u200e\u200f\u2028\u2029]")
_SPACES = re.compile(r"[ \t]{2,}")


def clean_text(value: object, *, max_length: int = 2000, multiline: bool = False) -> str:
    """متن امن و کوتاه‌شده. مقدار غیرمتنی به رشته تبدیل می‌شود."""
    text = "" if value is None else str(value)
    text = unicodedata.normalize("NFKC", text)
    text = _CONTROL.sub("", text)
    text = _BIDI.sub("", text)
    if not multiline:
        text = text.replace("\r", " ").replace("\n", " ")
        text = _SPACES.sub(" ", text)
    text = text.strip()
    return text[: max(0, int(max_length))]


def clean_multiline(value: object, *, max_length: int = 5000) -> str:
    return clean_text(value, max_length=max_length, multiline=True)


def has_control_chars(value: str) -> bool:
    return bool(_CONTROL.search(value or ""))


def safe_filename(name: str, *, fallback: str = "file") -> str:
    """نام فایل بدون مسیر/کاراکتر خطرناک (برای آپلودهای آینده)."""
    base = (name or "").replace("\\", "/").rsplit("/", 1)[-1]
    base = _CONTROL.sub("", base).strip().strip(".")
    base = re.sub(r"[^A-Za-z0-9._-]+", "-", base)
    base = re.sub(r"-{2,}", "-", base).strip(".-")
    return (base or fallback)[:120]
