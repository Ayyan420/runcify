import logging

from django.db import transaction

from notifications.models import Notification

log = logging.getLogger(__name__)

# Kinds that already send their own email from billing/tasks.py, so they are never emailed a second time here.
ALREADY_EMAILED = {"trial_ending", "subscription_past_due", "subscription_expired"}
# Kinds a person gets by email unless they switch them off. Everything else is dashboard-only until they switch it on.
EMAIL_BY_DEFAULT = {
    "backup_failed", "deployment_failed", "alert_triggered", "payment_received", "payment_rejected",
    "storage_quota_warning", "environment_migrated", "operator_message",
}
BILLING_KINDS = {"payment_received", "payment_rejected"}


def emailable_kinds() -> list[tuple[str, str]]:
    return [(k, label) for k, label in Notification.KIND_CHOICES if k not in ALREADY_EMAILED]


def wants_email(user, kind: str, prefs: dict | None = None) -> bool:
    if prefs is None:
        prefs = dict(user.notification_preferences.values_list("kind", "email"))
    return prefs.get(kind, kind in EMAIL_BY_DEFAULT)


def recipients(project, kind: str) -> list:
    """Owner and admins of the project (plus billing viewers for money events) who have not switched this kind off."""
    from projects.models import ProjectMember

    roles = {"owner", "manager", "admin"} | ({"billing_viewer"} if kind in BILLING_KINDS else set())
    users = {project.workspace.owner_id: project.workspace.owner}
    for m in ProjectMember.objects.filter(project=project, role__in=roles).select_related("user"):
        users[m.user_id] = m.user
    return [u for u in users.values() if u.is_active and wants_email(u, kind)]


def send_emails(notification_id) -> int:
    from branding.email_delivery import send_platform_email

    n = Notification.objects.select_related("project__workspace__owner").filter(pk=notification_id).first()
    if not n or n.kind in ALREADY_EMAILED:
        return 0
    sent = 0
    for user in recipients(n.project, n.kind):
        try:
            send_platform_email(user.email, f"[{n.project.name}] {n.title}", n.message or n.title)
            sent += 1
        except Exception:
            log.exception("notification email to a recipient failed")
    return sent


def notify_project(project, kind: str, title: str, message: str = "", severity: str = "warning") -> Notification:
    """Single entry point for creating a customer-facing dashboard notification -- see Notification's docstring.

    Also emails the project's owner and admins once the surrounding transaction commits, unless they opted out.
    """
    n = Notification.objects.create(project=project, kind=kind, severity=severity, title=title, message=message)
    if kind not in ALREADY_EMAILED:
        from notifications.tasks import email_notification

        transaction.on_commit(lambda: email_notification.delay(str(n.id)))
    return n
