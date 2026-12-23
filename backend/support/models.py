from django.conf import settings
from core.files import ticket_upload_to
from django.db import models

from billing.models import _private_storage
from core.models import TimestampedModel


class Ticket(TimestampedModel):
    """A customer's request for help. Customers see only their own; staff work them in the admin."""

    STATUS_CHOICES = [("open", "Open"), ("answered", "Answered"), ("closed", "Closed")]
    PRIORITY_CHOICES = [("low", "Low"), ("normal", "Normal"), ("high", "High"), ("urgent", "Urgent")]

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="support_tickets")
    project = models.ForeignKey("projects.Project", on_delete=models.SET_NULL, null=True, blank=True, related_name="support_tickets")
    subject = models.CharField(max_length=200)
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default="open")
    CATEGORY_CHOICES = [("general", "General"), ("technical", "Technical"), ("billing", "Billing"), ("migration", "Version migration")]
    category = models.CharField(max_length=12, choices=CATEGORY_CHOICES, default="general")
    priority = models.CharField(max_length=10, choices=PRIORITY_CHOICES, default="normal")
    rating = models.PositiveSmallIntegerField(null=True, blank=True, help_text="1-5, left by the customer after closing.")
    rating_comment = models.CharField(max_length=500, blank=True, help_text="What the customer said about the help they got.")
    assigned_to = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="assigned_tickets",
        limit_choices_to={"is_staff": True}, help_text="The staff member working this ticket. Never shown to the customer.",
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-updated_at"]

    def __str__(self):
        return f"#{str(self.id)[:8]} {self.subject}"


class TicketMessage(TimestampedModel):
    ticket = models.ForeignKey(Ticket, on_delete=models.CASCADE, related_name="messages")
    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+")
    is_staff_reply = models.BooleanField(default=False)
    is_internal = models.BooleanField(default=False, help_text="A note for staff only. The customer never sees it and is not e-mailed.")
    body = models.TextField(max_length=10000)

    class Meta:
        ordering = ["created_at"]

    def __str__(self):
        return f"{'staff' if self.is_staff_reply else 'customer'} on {self.ticket}"


class TicketAttachment(TimestampedModel):
    """A file on a ticket message (screenshot, log). Stored privately; served only to the ticket's owner and staff."""

    message = models.ForeignKey(TicketMessage, on_delete=models.CASCADE, related_name="attachments")
    file = models.FileField(upload_to=ticket_upload_to, storage=_private_storage)
    name = models.CharField(max_length=200)
    size = models.PositiveIntegerField()
    content_type = models.CharField(max_length=60)
