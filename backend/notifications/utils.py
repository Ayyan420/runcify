import logging

from django.db import transaction

from notifications.models import Notification

log = logging.getLogger(__name__)

# Kinds that already send their own email from billing/tasks.py, so they are never emailed a second time here.
ALREADY_EMAILED = {"trial_ending", "subscription_past_due", "subscription_expired"}
# Kinds a person gets by email unless they switch them off. Everything else is dashboard-only until they switch it on.
EMAIL_BY_DEFAULT = {
    "backup_failed", "deployment_failed", "alert_triggered", "payment_received", "payment_rejected",
    "storage_quota_warning", "certificate_expiring", "environment_migrated", "operator_message",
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
    from notifications.tasks import email_notification, webhook_notification

    if kind not in ALREADY_EMAILED:
        transaction.on_commit(lambda: email_notification.delay(str(n.id)))
    transaction.on_commit(lambda: webhook_notification.delay(str(n.id)))
    return n


def _is_public_url(url: str) -> bool:
    from urllib.parse import urlparse

    from environments.monitoring import _is_public_host

    parts = urlparse(url)
    return parts.scheme == "https" and bool(parts.hostname) and _is_public_host(parts.hostname)


def webhook_body(kind: str, n: Notification) -> dict:
    text = f"[{n.project.name}] {n.title}" + (f"\n{n.message}" if n.message else "")
    if kind == "slack":
        return {"text": text}
    if kind == "discord":
        return {"content": text[:1900]}
    return {"project": n.project.name, "kind": n.kind, "severity": n.severity, "title": n.title, "message": n.message}


def send_webhooks(notification_id, only=None, notification=None) -> int:
    """Post one notification to every enabled webhook of its project. Only https and public addresses are called."""
    import requests
    from django.utils import timezone

    from notifications.models import NotificationWebhook

    n = notification or Notification.objects.select_related("project").filter(pk=notification_id).first()
    if not n:
        return 0
    sent = 0
    hooks = [only] if only else NotificationWebhook.objects.filter(project=n.project, enabled=True)
    for hook in hooks:
        try:
            if not _is_public_url(hook.url):
                status = "blocked: the address must be https and public"
            else:
                r = requests.post(hook.url, json=webhook_body(hook.kind, n), timeout=8, allow_redirects=False)
                status = f"ok {r.status_code}" if r.status_code < 300 else f"failed {r.status_code}"
                sent += r.status_code < 300
        except Exception as exc:
            log.warning("webhook delivery failed: %s", type(exc).__name__)
            status = f"failed: {type(exc).__name__}"
        NotificationWebhook.objects.filter(pk=hook.pk).update(last_status=status[:200], last_sent_at=timezone.now())
    return sent
