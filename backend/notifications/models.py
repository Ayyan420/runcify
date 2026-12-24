from django.db import models
from encrypted_model_fields.fields import EncryptedTextField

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
        ("deployment_succeeded", "Deployment succeeded"),
        ("certificate_expiring", "Certificate running out"),
        ("environment_sleeping", "Environment asleep"),
        ("payment_received", "Payment received"),
        ("payment_rejected", "Payment rejected"),
        ("alert_triggered", "Alert triggered"),
        ("alert_resolved", "Alert resolved"),
        ("trial_ending", "Trial ending soon"),
        ("subscription_past_due", "Payment past due"),
        ("subscription_expired", "Subscription expired"),
        # infrastructure/tasks.py's check_storage_capacity: this project's
        # own real disk usage (plan.storage_gb + extra_storage_gb) has
        # crossed within PlatformConfig.min_free_disk_percent of its
        # quota -- distinct from the operator-only alert about a whole
        # shared server running low (branding.alerts.alert_operator),
        # which a customer has no way to act on.
        ("storage_quota_warning", "Storage nearing quota"),
        # environments/dedicated_migration_tasks.py: a real, automated
        # system event (an environment finished moving onto a dedicated
        # server) -- kept distinct from "operator_message" below, which is
        # reserved for a human hand-typing a note, never an automated one.
        ("environment_migrated", "Moved to dedicated hosting"),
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


class NotificationPreference(models.Model):
    """One person's choice to get, or not get, an email for a kind of notification. No row = the default for that kind."""

    user = models.ForeignKey("accounts.User", on_delete=models.CASCADE, related_name="notification_preferences")
    kind = models.CharField(max_length=30)
    email = models.BooleanField(default=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["user", "kind"], name="uniq_notifpref_user_kind")]


class EmailLog(models.Model):
    """One row per e-mail the platform tried to send, so support can answer "did my e-mail go out?". Bodies are never stored."""

    OUTCOMES = [("sent", "Sent"), ("console", "Not sent (no e-mail set up, printed to the server log)"), ("failed", "Failed")]
    to_email = models.CharField(max_length=254, db_index=True)
    subject = models.CharField(max_length=300)
    outcome = models.CharField(max_length=10, choices=OUTCOMES)
    error = models.CharField(max_length=300, blank=True)
    attachments = models.PositiveSmallIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.outcome}: {self.subject} -> {self.to_email}"


class Broadcast(models.Model):
    """A message staff sent to many people at once: kept as a log of what was sent, to whom, and by whom."""

    AUDIENCES = [("all", "Every active customer"), ("owners", "Workspace owners only"), ("staff", "Platform staff only"), ("people", "Specific people")]
    title = models.CharField(max_length=200)
    body = models.TextField(blank=True)
    level = models.CharField(max_length=10, default="info")
    link = models.CharField(max_length=300, blank=True)
    audience = models.CharField(max_length=10, choices=AUDIENCES, default="all")
    send_email = models.BooleanField(default=False)
    people = models.PositiveIntegerField(default=0, help_text="How many people it was meant for.")
    bells = models.PositiveIntegerField(default=0, help_text="How many projects got a bell notification.")
    emailed = models.PositiveIntegerField(default=0)
    email_failed = models.PositiveIntegerField(default=0)
    created_by = models.ForeignKey("accounts.User", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.title} ({self.audience})"


class NotificationWebhook(TimestampedModel):
    """A chat or HTTP address a project's notifications are also sent to (Slack, Discord or a plain JSON webhook)."""

    KIND_CHOICES = [("slack", "Slack"), ("discord", "Discord"), ("generic", "Generic JSON")]

    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="webhooks")
    kind = models.CharField(max_length=10, choices=KIND_CHOICES, default="generic")
    label = models.CharField(max_length=80, blank=True)
    # The address is a secret (anyone holding it can post to the channel), so it is stored encrypted.
    url = EncryptedTextField()
    enabled = models.BooleanField(default=True)
    last_status = models.CharField(max_length=200, blank=True)
    last_sent_at = models.DateTimeField(null=True, blank=True)

    def __str__(self):
        return f"{self.project} -- {self.get_kind_display()} {self.label}".strip()
