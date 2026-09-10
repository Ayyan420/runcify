import uuid

from django.db import models


class TimestampedModel(models.Model):
    """Base for every table: UUID pk + created_at, per docs/dev/03-data-model.md."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        abstract = True


class SoftDeleteQuerySet(models.QuerySet):
    def alive(self):
        return self.filter(deleted_at__isnull=True)


class SoftDeleteModel(TimestampedModel):
    """
    Business records (Project, Subscription, etc.) are soft-deleted, never
    hard-deleted -- see docs/dev/03-data-model.md. Transient records
    (expired dev environments, throwaway restore targets) don't need this.
    """

    deleted_at = models.DateTimeField(null=True, blank=True)

    objects = SoftDeleteQuerySet.as_manager()

    class Meta:
        abstract = True

    def soft_delete(self):
        from django.utils import timezone

        self.deleted_at = timezone.now()
        self.save(update_fields=["deleted_at"])


class WorkspaceScopedQuerySet(models.QuerySet):
    """
    Enforces the multi-tenant query rule from docs/dev/03-data-model.md:
    every query for a workspace-owned resource must be filterable down to
    the requesting user's workspaces at the queryset level, not just in the
    view. Models using this must define `workspace_lookup` -- the ORM path
    from this model to Workspace (e.g. "project__workspace").
    """

    workspace_lookup = "workspace"

    def for_user(self, user):
        if user.is_superuser:
            return self
        lookup = f"{self.workspace_lookup}__owner"
        return self.filter(**{lookup: user})
