"""Who may see and use the backups of a project.

By default a project's backups are open to its whole team (each action still needs the person's role). Staff can hide them
(Project.backups_open off): then nobody on the customer's team sees them, the owner included, until staff open them again or give one
person a grant (every backup, or one specific backup). Automatic backups keep running either way. Staff always see everything."""
from django.db.models import Q
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied

from environments.models import BackupGrant

HIDDEN_MESSAGE = ("Backups of this project are not open to you. Use the Backups tab to ask for access: say what you need, "
                  "and the platform team will answer and can give you access to all backups or to one.")


def active_grants(user, project=None):
    qs = BackupGrant.objects.filter(user=user, revoked=False).filter(Q(expires_at__isnull=True) | Q(expires_at__gt=timezone.now()))
    return qs.filter(project=project) if project is not None else qs


def level(user, project) -> str:
    """'all' (everything their role allows), 'some' (only backups shared with them) or 'none'."""
    if getattr(user, "is_staff", False) or project.backups_open:
        return "all"
    grants = active_grants(user, project)
    if grants.filter(backup__isnull=True).exists():
        return "all"
    return "some" if grants.exists() else "none"


def require_all(user, project) -> None:
    if level(user, project) != "all":
        raise PermissionDenied(HIDDEN_MESSAGE)


def visible_backups(user, project, qs):
    lvl = level(user, project)
    if lvl == "all":
        return qs
    if lvl == "none":
        return qs.none()
    return qs.filter(id__in=active_grants(user, project).filter(backup__isnull=False).values_list("backup_id", flat=True))


def may_download(user, backup) -> bool:
    project = backup.environment.project
    if level(user, project) == "all":
        return True
    return active_grants(user, project).filter(backup=backup).exists()
