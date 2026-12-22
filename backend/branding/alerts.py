"""
Real operator alerting for conditions serious enough to page a human --
distinct from audit.models.record(), which writes an audit-trail row
nobody necessarily looks at until they go searching. Before this, nothing
in the codebase notified anyone when a backup failed; the only signal was
an AuditEvent sitting in a table.

Sends through the same real, already-proven EmailConfig/send_platform_email
path used for customer email (docs/dev's Gmail SMTP wiring) -- reuses
BrandConfig.support_email as the destination, since that's already the
operator's own real contact address, not a new setting to configure.
"""

from branding.email_delivery import send_platform_email
from branding.models import BrandConfig


def alert_operator(subject: str, body: str) -> bool:
    brand = BrandConfig.objects.first()
    if not brand or not brand.support_email:
        return False
    return send_platform_email(brand.support_email, f"[{brand.product_name or 'Runcify'} alert] {subject}", body)
