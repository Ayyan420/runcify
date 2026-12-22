"""One place that answers "which domain do free environment addresses live under?"."""

import ipaddress
import re

from django.conf import settings

PLACEHOLDERS = ("", "apps.example.com")


def _server_ip() -> str:
    """The IPv4 address of the first active server, or '' (a hostname is not an IP)."""
    from infrastructure.models import Server

    for host in Server.objects.filter(status="active").order_by("created_at").values_list("hostname_or_ip", flat=True):
        try:
            ip = ipaddress.ip_address(host.strip())
        except ValueError:
            continue
        if ip.version == 4 and ip.is_global:
            return str(ip)
    return ""


def ip_domain(ip: str) -> str:
    """With no domain of your own: 203.0.113.7 -> 203-0-113-7.sslip.io. sslip.io answers every name under it with that IP, so addresses work with no DNS setup."""
    return re.sub(r"[^0-9]", "-", ip) + ".sslip.io"


def default_environment_domain() -> str:
    """The operator's BrandConfig value, else the DEFAULT_ENVIRONMENT_DOMAIN setting; when neither was set to a real domain, the server's own IP through sslip.io."""
    from branding.models import BrandConfig

    brand = BrandConfig.objects.first()
    chosen = (brand.default_environment_domain if brand else "") or settings.DEFAULT_ENVIRONMENT_DOMAIN
    if chosen in PLACEHOLDERS:
        ip = _server_ip()
        if ip:
            return ip_domain(ip)
    return chosen
