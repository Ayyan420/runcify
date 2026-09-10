from django.conf import settings
from django.db import models

from core.models import TimestampedModel


class AuditEvent(TimestampedModel):
    """
    docs/dev/03-data-model.md: every state-changing action writes one of
    these -- customer AND staff actions alike, per
    docs/dev/08-security-model.md ("staff actions must be in that trail too").
    """

    actor_user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="audit_events",
        help_text="Null for system-triggered events (e.g. the nightly billing job).",
    )
    action = models.CharField(max_length=100)  # e.g. "deployment.triggered"
    target_type = models.CharField(max_length=100)
    target_id = models.UUIDField()
    metadata = models.JSONField(default=dict, blank=True)

    class Meta:
        indexes = [models.Index(fields=["target_type", "target_id"])]
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.action} on {self.target_type}:{self.target_id}"


def record(action, target, actor=None, **metadata):
    """Helper every app should use instead of creating AuditEvent directly."""
    return AuditEvent.objects.create(
        actor_user=actor,
        action=action,
        target_type=target.__class__.__name__,
        target_id=target.pk,
        metadata=metadata,
    )
