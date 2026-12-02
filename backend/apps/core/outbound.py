"""محافظت SSRF برای همهٔ فراخوان‌های خروجی (SMS، درگاه پرداخت، webhook).

قبل از اتصال:
- فقط http/https
- ممنوعیت userinfo در URL
- resolve نام میزبان و رد loopback/private/link-local/reserved/multicast/metadata
- allowlist اختیاری میزبان (`SECURITY_OUTBOUND_ALLOWED_HOSTS`)

محدودیت شناخته‌شده: DNS rebinding بین resolve و اتصال؛ برای کاهش آن allowlist میزبان توصیه می‌شود.
"""
from __future__ import annotations

import ipaddress
import socket
from urllib.parse import urlparse
from urllib.request import Request, urlopen

from django.conf import settings

BLOCKED_HOSTNAMES = {"localhost", "localhost.localdomain", "metadata.google.internal", "metadata", "instance-data"}


class OutboundBlocked(Exception):
    """URL خروجی مجاز نیست (SSRF/پیکربندی ناامن)."""


def _resolved_addresses(hostname: str, port: int) -> set[str]:
    try:
        infos = socket.getaddrinfo(hostname, port, type=socket.SOCK_STREAM)
    except OSError as exc:
        raise OutboundBlocked(f"resolve_failed:{hostname}") from exc
    return {info[4][0] for info in infos}


def _is_forbidden_ip(raw: str) -> bool:
    try:
        address = ipaddress.ip_address(raw)
    except ValueError:
        return True
    if address.version == 6 and address.ipv4_mapped:
        address = address.ipv4_mapped
    return (
        address.is_private
        or address.is_loopback
        or address.is_link_local
        or address.is_reserved
        or address.is_multicast
        or address.is_unspecified
    )


def validate_outbound_url(url: str, *, allowed_hosts: list[str] | tuple[str, ...] | None = None, allow_private: bool | None = None) -> str:
    """URL را اعتبارسنجی و همان URL را برمی‌گرداند؛ در غیر این صورت OutboundBlocked."""
    parsed = urlparse(url or "")
    if parsed.scheme not in {"http", "https"}:
        raise OutboundBlocked("invalid_scheme")
    if parsed.username or parsed.password:
        raise OutboundBlocked("userinfo_not_allowed")
    host = (parsed.hostname or "").strip().lower().rstrip(".")
    if not host:
        raise OutboundBlocked("missing_host")
    if host in BLOCKED_HOSTNAMES or host.endswith(".local") or host.endswith(".internal"):
        raise OutboundBlocked("blocked_hostname")
    allowlist = list(allowed_hosts if allowed_hosts is not None else getattr(settings, "SECURITY_OUTBOUND_ALLOWED_HOSTS", []))
    allowlist = [item.strip().lower().rstrip(".") for item in allowlist if str(item).strip()]
    if allowlist:
        if not any(host == item or (item.startswith(".") and host.endswith(item)) for item in allowlist):
            raise OutboundBlocked("host_not_allowlisted")
    if allow_private is None:
        allow_private = bool(getattr(settings, "SECURITY_ALLOW_PRIVATE_OUTBOUND", False))
    if allow_private:
        return url
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    # اگر خود میزبان IP باشد، همان را بسنج؛ در غیر این صورت همهٔ رکوردهای DNS.
    try:
        literal = ipaddress.ip_address(host)
    except ValueError:
        addresses = _resolved_addresses(host, port)
        if not addresses:
            raise OutboundBlocked("no_address")
    else:
        addresses = {str(literal)}
    for address in addresses:
        if _is_forbidden_ip(address):
            raise OutboundBlocked("private_address")
    return url


def safe_urlopen(request: Request | str, *, timeout: float = 10.0, allowed_hosts=None):
    """`urlopen` با اعتبارسنجی SSRF. ورودی می‌تواند URL یا `Request` باشد."""
    url = request.full_url if isinstance(request, Request) else str(request)
    validate_outbound_url(url, allowed_hosts=allowed_hosts)
    return urlopen(request, timeout=timeout)  # noqa: S310 — URL اعتبارسنجی شده است
