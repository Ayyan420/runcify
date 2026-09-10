def client_ip_from_headers(headers, fallback: str = "") -> str:
    """
    Resolve the original client IP from trusted reverse-proxy headers when
    present, falling back to the direct peer address. For X-Forwarded-For,
    the left-most address is the original client.
    """
    for name in ("CF-Connecting-IP", "True-Client-IP", "X-Real-IP"):
        value = headers.get(name) if headers else None
        if value:
            return value.split(",")[0].strip()
    forwarded_for = headers.get("X-Forwarded-For") if headers else None
    if forwarded_for:
        return forwarded_for.split(",")[0].strip()
    return fallback or ""
