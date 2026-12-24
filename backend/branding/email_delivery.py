import base64
from email.mime.application import MIMEApplication
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText

import requests
from django.conf import settings
from django.core.mail import EmailMessage, get_connection

from branding.models import BrandConfig, EmailConfig

GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
GMAIL_SEND_URL = "https://gmail.googleapis.com/gmail/v1/users/me/messages/send"
MICROSOFT_GRAPH_SEND_URL = "https://graph.microsoft.com/v1.0/users/{sender}/sendMail"


def _sender(config: EmailConfig) -> str:
    return f"{config.from_name} <{config.from_email}>" if config.from_name else config.from_email


def _send_smtp(config: EmailConfig, to_email: str, subject: str, body: str, product_name: str, attachments=()):
    connection = get_connection(
        backend="django.core.mail.backends.smtp.EmailBackend",
        host=config.host,
        port=config.port,
        username=config.username or None,
        password=config.password or None,
        use_tls=config.security == "starttls",
        use_ssl=config.security == "ssl",
        timeout=config.timeout_seconds,
    )
    message = EmailMessage(
        subject=subject,
        body=body,
        from_email=_sender(config),
        to=[to_email],
        reply_to=[config.reply_to_email] if config.reply_to_email else None,
        connection=connection,
    )
    for name, data, mimetype in attachments:
        message.attach(name, data, mimetype)
    message.extra_headers = {"X-Platform": product_name, "X-Frontend-URL": settings.FRONTEND_URL}
    message.send(fail_silently=False)


class EmailDeliveryError(Exception):
    pass


def _google_access_token(config: EmailConfig) -> str:
    if not (config.oauth_client_id and config.oauth_client_secret and config.oauth_refresh_token):
        raise EmailDeliveryError(
            "Gmail API sending needs oauth_client_id/oauth_client_secret/oauth_refresh_token "
            "from a Google Cloud Console OAuth app -- see docs/install/07-secrets-and-integrations.md."
        )
    res = requests.post(
        GOOGLE_TOKEN_URL,
        data={
            "client_id": config.oauth_client_id,
            "client_secret": config.oauth_client_secret,
            "refresh_token": config.oauth_refresh_token,
            "grant_type": "refresh_token",
        },
        timeout=15,
    )
    if res.status_code >= 400:
        raise EmailDeliveryError(f"Google token refresh failed: {res.text[:300]}")
    token = res.json().get("access_token")
    if not token:
        raise EmailDeliveryError("Google token refresh response had no access_token.")
    return token


def _send_gmail_api(config: EmailConfig, to_email: str, subject: str, body: str, attachments=()):
    access_token = _google_access_token(config)
    if attachments:
        mime = MIMEMultipart()
        mime.attach(MIMEText(body))
        for name, data, mimetype in attachments:
            part = MIMEApplication(data, _subtype=mimetype.split("/")[-1])
            part.add_header("Content-Disposition", "attachment", filename=name)
            mime.attach(part)
    else:
        mime = MIMEText(body)
    mime["to"] = to_email
    mime["from"] = _sender(config)
    mime["subject"] = subject
    if config.reply_to_email:
        mime["reply-to"] = config.reply_to_email
    raw = base64.urlsafe_b64encode(mime.as_bytes()).decode()
    res = requests.post(
        GMAIL_SEND_URL,
        headers={"Authorization": f"Bearer {access_token}"},
        json={"raw": raw},
        timeout=15,
    )
    if res.status_code >= 400:
        raise EmailDeliveryError(f"Gmail API send failed: {res.text[:300]}")


def _microsoft_access_token(config: EmailConfig) -> str:
    if not (config.oauth_client_id and config.oauth_client_secret and config.oauth_refresh_token):
        raise EmailDeliveryError(
            "Microsoft Graph sending needs oauth_client_id/oauth_client_secret/oauth_refresh_token "
            "from an Azure Portal app registration -- see docs/install/07-secrets-and-integrations.md."
        )
    tenant = config.oauth_tenant_id or "common"
    res = requests.post(
        f"https://login.microsoftonline.com/{tenant}/oauth2/v2.0/token",
        data={
            "client_id": config.oauth_client_id,
            "client_secret": config.oauth_client_secret,
            "refresh_token": config.oauth_refresh_token,
            "grant_type": "refresh_token",
            "scope": "https://graph.microsoft.com/Mail.Send offline_access",
        },
        timeout=15,
    )
    if res.status_code >= 400:
        raise EmailDeliveryError(f"Microsoft token refresh failed: {res.text[:300]}")
    token = res.json().get("access_token")
    if not token:
        raise EmailDeliveryError("Microsoft token refresh response had no access_token.")
    return token


def _send_microsoft_graph(config: EmailConfig, to_email: str, subject: str, body: str, attachments=()):
    access_token = _microsoft_access_token(config)
    payload = {
        "message": {
            "subject": subject,
            "body": {"contentType": "Text", "content": body},
            "toRecipients": [{"emailAddress": {"address": to_email}}],
            "replyTo": (
                [{"emailAddress": {"address": config.reply_to_email}}] if config.reply_to_email else []
            ),
        },
        "saveToSentItems": "false",
    }
    if attachments:
        payload["message"]["attachments"] = [
            {"@odata.type": "#microsoft.graph.fileAttachment", "name": name, "contentType": mimetype, "contentBytes": base64.b64encode(data).decode()}
            for name, data, mimetype in attachments
        ]
    res = requests.post(
        MICROSOFT_GRAPH_SEND_URL.format(sender=config.from_email),
        headers={"Authorization": f"Bearer {access_token}"},
        json=payload,
        timeout=15,
    )
    if res.status_code >= 400:
        raise EmailDeliveryError(f"Microsoft Graph send failed: {res.text[:300]}")


def send_platform_email(to_email: str, subject: str, body: str, attachments=()) -> bool:
    """Sends one e-mail and records the outcome in notifications.EmailLog (never the body)."""
    try:
        sent = _send_platform_email(to_email, subject, body, attachments)
    except Exception as exc:
        _log_email(to_email, subject, "failed", str(exc), attachments)
        raise
    _log_email(to_email, subject, "sent" if sent else "console", "", attachments)
    return sent


def _log_email(to_email, subject, outcome, error, attachments):
    try:
        from notifications.models import EmailLog

        EmailLog.objects.create(to_email=str(to_email)[:254], subject=str(subject)[:300], outcome=outcome, error=error[:300], attachments=len(attachments or ()))
    except Exception:  # noqa: BLE001  (a log problem must never stop an e-mail)
        pass


def delivers() -> bool:
    """Whether e-mail really leaves this installation (not only printed to the console)."""
    config = EmailConfig.objects.first()
    return bool(config and config.enabled and config.provider != "console" and (config.provider.endswith("_oauth") or config.host))


def _send_platform_email(to_email: str, subject: str, body: str, attachments=()) -> bool:
    """
    Send a customer email through the operator-managed email configuration. attachments is a list of (filename, bytes, mimetype).
    Returns False when mail is intentionally falling back to dev console
    output so callers can continue non-critical flows. Raises
    EmailDeliveryError for a configured-but-failing OAuth provider so
    callers that need to know delivery actually happened (e.g. OTP codes)
    can surface that instead of silently succeeding.
    """
    config = EmailConfig.objects.first()
    brand = BrandConfig.objects.first()
    product_name = brand.product_name if brand else "Runcify"

    if not config or not config.enabled or config.provider == "console":
        print(f"[dev-email] To: {to_email}\n[dev-email] Subject: {subject}\n{body}")
        return False

    if config.provider == "gmail_oauth":
        _send_gmail_api(config, to_email, subject, body, attachments)
        return True
    if config.provider == "microsoft_oauth":
        _send_microsoft_graph(config, to_email, subject, body, attachments)
        return True

    if not config.host:
        print(f"[dev-email] To: {to_email}\n[dev-email] Subject: {subject}\n{body}")
        return False
    _send_smtp(config, to_email, subject, body, product_name, attachments)
    return True
