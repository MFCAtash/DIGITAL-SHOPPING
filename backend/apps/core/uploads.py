"""محدودیت آپلود فایل (حجم، پسوند، MIME و امضای فایل).

پروژه فعلاً آپلود کاربر ندارد، اما این ماژول مرجع واحد برای هر آپلود آینده است تا
قواعد امنیتی پراکنده و ناهمگون نشوند. امضای فایل (magic bytes) بر Content-Type اعلامی
اولویت دارد؛ مهاجم می‌تواند Content-Type را جعل کند.
"""
from __future__ import annotations

from pathlib import Path

from django.conf import settings

from .sanitize import safe_filename


class UploadRejected(Exception):
    def __init__(self, code: str, message: str = ""):
        super().__init__(code)
        self.code, self.message = code, message


MAGIC = {
    ".jpg": (b"\xff\xd8\xff",),
    ".jpeg": (b"\xff\xd8\xff",),
    ".png": (b"\x89PNG\r\n\x1a\n",),
    ".webp": (b"RIFF",),  # با بررسی WEBP در offset 8
    ".pdf": (b"%PDF-",),
}


def _detect_ok(head: bytes, extension: str) -> bool:
    signatures = MAGIC.get(extension, ())
    if not signatures:
        return True
    if extension == ".webp":
        return head[:4] == b"RIFF" and head[8:12] == b"WEBP"
    return any(head.startswith(sig) for sig in signatures)


def validate_upload(
    uploaded,
    *,
    allowed_extensions: set[str] | None = None,
    allowed_content_types: set[str] | None = None,
    max_bytes: int | None = None,
) -> str:
    """فایل را می‌سنجد و نام امن برمی‌گرداند. در غیر این صورت UploadRejected."""
    max_bytes = int(max_bytes if max_bytes is not None else getattr(settings, "SECURITY_MAX_UPLOAD_BYTES", 5 * 1024 * 1024))
    allowed_extensions = {e.lower() for e in (allowed_extensions or getattr(settings, "SECURITY_ALLOWED_UPLOAD_EXTENSIONS", [".jpg", ".jpeg", ".png", ".webp", ".pdf"]))}
    allowed_content_types = {c.lower() for c in (allowed_content_types or getattr(settings, "SECURITY_ALLOWED_UPLOAD_TYPES", ["image/jpeg", "image/png", "image/webp", "application/pdf"]))}

    name = safe_filename(getattr(uploaded, "name", ""))
    extension = Path(name).suffix.lower()
    if extension not in allowed_extensions:
        raise UploadRejected("upload_extension", "پسوند فایل مجاز نیست.")
    content_type = str(getattr(uploaded, "content_type", "") or "").lower().split(";")[0].strip()
    if content_type and content_type not in allowed_content_types:
        raise UploadRejected("upload_content_type", "نوع فایل مجاز نیست.")
    size = int(getattr(uploaded, "size", 0) or 0)
    if size <= 0:
        raise UploadRejected("upload_empty", "فایل خالی است.")
    if size > max_bytes:
        raise UploadRejected("upload_too_large", "حجم فایل بیش از حد مجاز است.")
    uploaded.seek(0)
    head = uploaded.read(16)
    uploaded.seek(0)
    if not _detect_ok(head, extension):
        raise UploadRejected("upload_signature", "محتوای فایل با پسوند آن هم‌خوانی ندارد.")
    return name
