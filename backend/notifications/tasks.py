from celery import shared_task

from notifications.utils import send_emails


@shared_task
def email_notification(notification_id: str) -> int:
    return send_emails(notification_id)


@shared_task
def webhook_notification(notification_id: str) -> int:
    from notifications.utils import send_webhooks

    return send_webhooks(notification_id)
