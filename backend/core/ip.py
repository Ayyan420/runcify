from django.conf import settings


def client_ip_from_headers(headers, fallback: str = "") -> str:
    """
    The visitor's address. X-Real-IP is written by Traefik, which replaces whatever the visitor sent.
    The Cloudflare header is only read with BEHIND_CLOUDFLARE=True: without Cloudflare in front, anybody can send it.
    In X-Forwarded-For the last address is the one our own proxy saw.
    """
    names = ("CF-Connecting-IP", "X-Real-IP") if settings.BEHIND_CLOUDFLARE else ("X-Real-IP",)
    for name in names:
        value = headers.get(name) if headers else None
        if value:
            return value.strip()
    forwarded_for = headers.get("X-Forwarded-For") if headers else None
    if forwarded_for:
        return forwarded_for.split(",")[-1].strip()
    return fallback or ""
