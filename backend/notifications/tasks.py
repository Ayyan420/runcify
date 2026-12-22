from celery import shared_task

from notifications.utils import send_emails


@shared_task
def email_notification(notification_id: str) -> int:
    return send_emails(notification_id)
