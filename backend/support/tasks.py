"""Scheduled upkeep of the support inbox."""

from datetime import timedelta

from celery import shared_task
from django.utils import timezone

from audit.models import record
from support.models import Ticket


@shared_task
def close_quiet_tickets() -> int:
    """Daily: an answered ticket nobody replied to for PlatformConfig.ticket_autoclose_days is closed. The customer can still reply, which opens it again."""
    from branding.models import PlatformConfig

    platform = PlatformConfig.objects.first()
    days = platform.ticket_autoclose_days if platform else 7
    if not days:
        return 0
    closed = 0
    for ticket in Ticket.objects.filter(status="answered", updated_at__lt=timezone.now() - timedelta(days=days)):
        ticket.status = "closed"
        ticket.save(update_fields=["status", "updated_at"])
        record("ticket.closed", ticket, reason="quiet", days=days)
        closed += 1
    return closed
