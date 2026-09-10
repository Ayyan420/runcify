from django.db import models

from core.models import TimestampedModel
from projects.models import Project


class Notification(TimestampedModel):
    """
    Real, project-scoped, customer-facing notifications -- shown on that
    project's dashboard to anyone who has access to it (same access rule
    as everything else project-scoped: Environment.objects.for_user() /
    Project.objects.for_user()). Distinct from branding.alerts.alert_operator,
    which pages the *platform operator* by email; this is what a
    *customer* sees about their own project inside the app itself.

    Before this, nothing surfaced backup failures, trial-ending reminders,
    or deployment failures inside the dashboard at all -- a customer had
    no way to know unless they went looking, and billing/tasks.py's
    _reminder_emails() was a literal `pass`.
    """

    KIND_CHOICES = [
        ("backup_failed", "Backup failed"),
        ("deployment_failed", "Deployment failed"),
        ("trial_ending", "Trial ending soon"),
        ("subscription_past_due", "Payment past due"),
        ("subscription_expired", "Subscription expired"),
        # Sent by an operator from Django Admin (notifications/admin.py),
        # not by an automated trigger -- e.g. "we're doing maintenance
        # tonight" or "please update your payment method". Always this
        # kind when hand-sent, never one of the automated kinds above, so
        # a customer can never mistake a manual note for a system-detected
        # event (or vice versa).
        ("operator_message", "Message from operator"),
    ]
    SEVERITY_CHOICES = [
        ("info", "Info"),
        ("warning", "Warning"),
        ("critical", "Critical"),
    ]

    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="notifications")
    kind = models.CharField(max_length=30, choices=KIND_CHOICES)
    severity = models.CharField(max_length=10, choices=SEVERITY_CHOICES, default="info")
    title = models.CharField(max_length=200)
    message = models.TextField(blank=True)
    read_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["project", "-created_at"])]

    def __str__(self):
        return f"{self.project} -- {self.title}"
