"""Prints a fresh staff sign-in code, for when e-mail is not set up and the admin asks for a verification code.

    python manage.py staff_code you@example.com

Only someone who can run commands on the server can use it, which is the point: it is the recovery path for the person who runs the install."""
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError

from accounts.mfa import STAFF_MFA_PURPOSE
from core.otp import generate_otp


class Command(BaseCommand):
    help = "Print a fresh 10-minute staff sign-in code for a staff user."

    def add_arguments(self, parser):
        parser.add_argument("email")

    def handle(self, *args, **opts):
        user = get_user_model().objects.filter(email__iexact=opts["email"], is_staff=True, is_active=True).first()
        if not user:
            raise CommandError("No active staff user with that email.")
        self.stdout.write(self.style.SUCCESS(f"Code for {user.email}: {generate_otp(STAFF_MFA_PURPOSE, str(user.id))}  (valid 10 minutes)"))
