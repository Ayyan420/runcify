from django.conf import settings
from django.db import models

from core.models import TimestampedModel


class Workspace(TimestampedModel):
    """
    docs/dev/03-data-model.md: one User + one Workspace is created per
    signup for MVP -- no invites yet (that's Phase 4, see docs/README.md).
    """

    name = models.CharField(max_length=255)
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="owned_workspaces"
    )

    def __str__(self):
        return self.name
