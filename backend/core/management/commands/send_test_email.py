from django.core.management.base import BaseCommand, CommandError

from branding.email_delivery import EmailDeliveryError, send_platform_email
from branding.models import EmailConfig


class Command(BaseCommand):
    help = "Sends a test email through the configured outgoing mail settings, to check they work."

    def add_arguments(self, parser):
        parser.add_argument("to", help="Address to send the test to")

    def handle(self, *args, to, **options):
        config = EmailConfig.objects.first()
        if not config or not config.enabled or config.provider == "console":
            self.stdout.write(self.style.WARNING("Outgoing email is not set up (Branding & platform > Email configuration): the message below only prints here."))
        try:
            real = send_platform_email(to, "Test email", "If you can read this, outgoing email works.")
        except EmailDeliveryError as exc:
            raise CommandError(f"Sending failed: {exc}")
        self.stdout.write(self.style.SUCCESS(f"Sent to {to}.") if real is not False else "Printed to the console only (no real delivery).")
