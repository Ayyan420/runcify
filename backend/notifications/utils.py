from notifications.models import Notification


def notify_project(project, kind: str, title: str, message: str = "", severity: str = "warning") -> Notification:
    """Single entry point for creating a customer-facing dashboard notification -- see Notification's docstring."""
    return Notification.objects.create(project=project, kind=kind, severity=severity, title=title, message=message)
