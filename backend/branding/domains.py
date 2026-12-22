"""One place that answers "which domain do free environment addresses live under?"."""

from django.conf import settings


def default_environment_domain() -> str:
    """The operator's BrandConfig value, else the DEFAULT_ENVIRONMENT_DOMAIN setting."""
    from branding.models import BrandConfig

    brand = BrandConfig.objects.first()
    if brand and brand.default_environment_domain:
        return brand.default_environment_domain
    return settings.DEFAULT_ENVIRONMENT_DOMAIN
