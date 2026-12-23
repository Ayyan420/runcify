"""
Checks that this install is ready to deploy, and says how to fix what is not.

    python manage.py doctor
"""

import shutil
import subprocess

from django.conf import settings
from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = "Check the install: secrets, database, Docker, proxy network, catalog, email, GitHub App."

    def handle(self, *args, **opts):
        results = []

        def check(name, ok, fix="", warn=False):
            results.append((name, ok, fix, warn))

        from branding.models import BrandConfig
        from billing.models import Plan
        from infrastructure.models import Server

        check("Running with DEBUG off", not settings.DEBUG, "Set DEBUG=False for production.", warn=True)
        check("Own DJANGO_SECRET_KEY", settings.SECRET_KEY != "dev-insecure-key-change-me", "Set DJANGO_SECRET_KEY.")
        check("Own FIELD_ENCRYPTION_KEY", settings.FIELD_ENCRYPTION_KEY != "_e8NqiTTalZXE_8ysHvUoMMMhJx03EvOvC7Pvs0uSIA=", "Set FIELD_ENCRYPTION_KEY (back it up).")
        check("Deploy engine is real", settings.DEPLOYMENT_ENGINE != "fake", "Set DEPLOYMENT_ENGINE=docker.", warn=True)
        check("Plans exist", Plan.objects.filter(is_active=True).exists(), "Run: python manage.py setup_runcify")
        check("A server is registered", Server.objects.filter(status="active").exists(), "Run setup_runcify, or add a Server in the admin.")
        brand = BrandConfig.objects.first()
        check("Support email set (alerts and tickets go here)", bool(brand and brand.support_email), "Set it in Admin, Branding.", warn=True)
        check("GitHub App configured", bool(settings.GITHUB_APP_ID and settings.GITHUB_APP_PRIVATE_KEY), "See docs/install/07-secrets-and-integrations.md.", warn=True)
        check("Stripe configured", bool(settings.STRIPE_SECRET_KEY), "Optional: needed for card payments.", warn=True)

        from core.heartbeat import stale_jobs

        late = stale_jobs()
        check("Scheduled jobs are running", not late, "Late: " + ", ".join(n.rsplit(".", 1)[-1] for n, _ in late) + ". Is celery beat and the worker running?", warn=True)

        docker = shutil.which("docker")
        check("Docker CLI installed", bool(docker), "Install Docker on the worker host.")
        if docker:
            ok = subprocess.run(["docker", "info"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=20).returncode == 0
            buildx = subprocess.run(["docker", "buildx", "version"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=20).returncode == 0
            check("Docker buildx installed (builds need it)", buildx, "Install the docker-buildx-plugin package.")
            check("Docker daemon reachable", ok, "Start Docker, and give this user access to the socket.")
            if ok:
                net = subprocess.run(["docker", "network", "inspect", settings_value("DOCKER_PROXY_NETWORK", "runcify-proxy")], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0
                check("Proxy network exists (created on first deploy)", net, "Fine on a fresh install; it is created on the first deploy.", warn=True)
        check("git installed", bool(shutil.which("git")), "Install git on the worker host.")

        failed = 0
        for name, ok, fix, warn in results:
            if ok:
                self.stdout.write(self.style.SUCCESS(f"  ok    {name}"))
            else:
                failed += 0 if warn else 1
                label = "warn" if warn else "FAIL"
                self.stdout.write((self.style.WARNING if warn else self.style.ERROR)(f"  {label}  {name}  ->  {fix}"))
        self.stdout.write("")
        self.stdout.write(self.style.ERROR(f"{failed} problem(s) to fix.") if failed else self.style.SUCCESS("Ready."))
        if failed:
            raise SystemExit(1)


def settings_value(name, default):
    from decouple import config

    return config(name, default=default)
