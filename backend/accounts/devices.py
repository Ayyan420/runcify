"""Tells a person by email when their account is signed in from a browser we have not seen before.

Only the browser and system *name* are remembered (as a hash plus a readable label like "Chrome on Linux"), never the address.
The first device ever seen is recorded silently. A failure here must never stop a sign-in."""
import hashlib
import logging
import re

from django.utils import timezone

logger = logging.getLogger("runcify.accounts")

BROWSERS = [("Edge", r"Edg/"), ("Opera", r"OPR/|Opera"), ("Firefox", r"Firefox/"), ("Chrome", r"Chrome/|CriOS/"), ("Safari", r"Safari/")]
SYSTEMS = [("Windows", r"Windows"), ("Android", r"Android"), ("iPhone", r"iPhone|iPad|iOS"), ("macOS", r"Mac OS X|Macintosh"), ("Linux", r"Linux|X11")]


def describe(user_agent: str) -> str:
    ua = user_agent or ""
    browser = next((n for n, rx in BROWSERS if re.search(rx, ua)), "Unknown browser")
    system = next((n for n, rx in SYSTEMS if re.search(rx, ua)), "unknown system")
    return f"{browser} on {system}"


def check(user, request) -> bool:
    """Records this sign-in. Returns True when it came from a new device (and the person was emailed)."""
    try:
        from accounts.models import KnownDevice

        label = describe(request.META.get("HTTP_USER_AGENT", ""))
        fingerprint = hashlib.sha256(f"{user.pk}|{label}".encode()).hexdigest()
        device, created = KnownDevice.objects.get_or_create(user=user, fingerprint=fingerprint, defaults={"label": label})
        if not created:
            device.save(update_fields=["last_seen"])
            return False
        if KnownDevice.objects.filter(user=user).count() <= 1:
            return False  # their first device
        from branding.email_delivery import send_platform_email
        from branding.models import BrandConfig
        from django.conf import settings

        brand = BrandConfig.objects.first()
        product = brand.product_name if brand else "Runcify"
        send_platform_email(
            user.email, f"New sign-in to your {product} account",
            f"Your account was just signed in from a new device: {label}, on {timezone.now():%d %b %Y at %H:%M} UTC.\n\n"
            f"If this was you, there is nothing to do. If not, change your password now and turn on two-factor sign-in in Settings: {settings.FRONTEND_URL.rstrip('/')}/settings",
        )
        return True
    except Exception:  # noqa: BLE001
        logger.exception("device check failed")
        return False
