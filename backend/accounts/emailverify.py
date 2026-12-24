"""Confirming an e-mail address. Until then an account cannot create projects, so free trials cannot be collected with made-up addresses."""
import logging
import uuid

from django.conf import settings
from django.core.cache import cache

from branding.email_delivery import delivers, send_platform_email
from branding.models import BrandConfig, PlatformConfig

log = logging.getLogger("runcify.accounts")


def must_confirm(user) -> bool:
    if user.email_verified or user.is_staff:
        return False
    platform = PlatformConfig.objects.first()
    return (platform is None or platform.require_verified_email) and delivers()


def send_link(user) -> bool:
    """False when the e-mail could not be sent. Never raises: the account exists either way, and the link can be asked for again."""
    token = uuid.uuid4().hex
    cache.set(f"email-verify:{token}", str(user.id), timeout=60 * 60 * 24)
    brand = BrandConfig.objects.first()
    name = brand.product_name if brand else "Runcify"
    try:
        return send_platform_email(
            user.email,
            f"Verify your {name} account",
            f"Welcome to {name}.\n\nVerify your email address:\n{settings.FRONTEND_URL}/login?verify={token}\n\nThis link expires in 24 hours. If you did not sign up, ignore this message.",
        )
    except Exception:
        log.exception("verification e-mail failed")
        return False
