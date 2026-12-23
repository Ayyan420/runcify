"""
First-run setup: makes a fresh install usable in one command.

    python manage.py setup_runcify --admin-email you@example.com

Idempotent. It only creates what is missing and never changes a row that
already exists, so prices and settings edited in the admin are safe.
"""

import os
import secrets
import shutil
import subprocess
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand
from django.db import transaction

from billing.models import Plan, PricingRule
from branding.models import BrandConfig, PlatformConfig
from infrastructure.models import DeploymentRegion, Server

# (name, stack, prod cpu, prod ram MB, staging cpu, staging ram MB, storage GB, staging count, extra ram, extra storage, workers)
GENERAL_PLANS = [
    ("Starter", 0.5, 512, 0.25, 256, 5, 1, 2, 10, 0),
    ("Pro", 1.0, 1024, 0.5, 512, 20, 1, 4, 40, 0),
    ("Business", 2.0, 4096, 1.0, 2048, 80, 2, 8, 160, 0),
]
ODOO_PLANS = [
    ("Odoo Standard", 2.0, 4096, 1.0, 2048, 30, 1, 4, 60, 2),
    ("Odoo Plus", 4.0, 8192, 2.0, 4096, 80, 2, 8, 160, 4),
]
# (resource, monthly cents, annual cents per unit)
PRICING = [
    ("cpu_core", 800, 8000),
    ("ram_gb", 400, 4000),
    ("storage_gb", 10, 100),
    ("worker", 300, 3000),
    ("staging_environment", 500, 5000),
]


def _machine():
    cpu = os.cpu_count() or 2
    ram_mb = 2048
    try:
        with open("/proc/meminfo") as fh:
            ram_mb = int(fh.readline().split()[1]) // 1024
    except (OSError, ValueError, IndexError):
        pass
    disk_gb = max(10, shutil.disk_usage("/").total // 1024**3)
    return cpu, ram_mb, disk_gb


class Command(BaseCommand):
    help = "Create the starter catalog (plans, pricing, region, this server, brand) and optionally an admin user."

    def add_arguments(self, parser):
        parser.add_argument("--product-name", default="Runcify")
        parser.add_argument("--admin-email", help="Create a superuser with this email if none exists.")
        parser.add_argument("--no-server", action="store_true", help="Do not register this machine as a server.")
        parser.add_argument("--server-ip", default="127.0.0.1", help="This machine's public address: what DNS must point at, and what free addresses are made of when there is no domain.")
        parser.add_argument("--region", default="local", help="Region code for the first region (default: local).")

    @transaction.atomic
    def handle(self, *args, **opts):
        made = []

        brand, created = BrandConfig.objects.get_or_create(defaults={"product_name": opts["product_name"]})
        if created:
            made.append("brand")
        platform, created = PlatformConfig.objects.get_or_create()
        if created:
            made.append("platform settings")
        if platform.backup_target == "s3":
            # An S3 target with no credentials makes every backup fail. Fall back to a folder on this machine.
            from environments.backup_storage import BackupStorageError, get_backup_storage

            try:
                get_backup_storage(platform)
            except BackupStorageError:
                PlatformConfig.objects.filter(pk=platform.pk).update(backup_target="local_directory")
                made.append("backups set to a local folder (S3 had no credentials)")

        for resource, monthly, annual in PRICING:
            _, created = PricingRule.objects.get_or_create(
                resource_type=resource, stack="",
                defaults={"unit_price_monthly_cents": monthly, "unit_price_annual_cents": annual},
            )
            if created:
                made.append(f"pricing:{resource}")

        plans = [(n, "any", *rest) for n, *rest in GENERAL_PLANS] + [(n, "odoo", *rest) for n, *rest in ODOO_PLANS]
        for name, stack, pc, pram, sc, sram, storage, staging, xram, xsto, workers in plans:
            plan, created = Plan.objects.get_or_create(
                name=name, stack=stack,
                defaults=dict(
                    production_cpu=Decimal(str(pc)), production_ram_mb=pram, production_workers=workers,
                    staging_cpu=Decimal(str(sc)), staging_ram_mb=sram, storage_gb=storage,
                    included_staging_count=staging, max_extra_ram_gb=xram // 10 if xram else 0,
                    max_extra_storage_gb=xsto, price_monthly_cents=0, price_annual_cents=0,
                ),
            )
            if created:
                plan.recalculate_price()
                made.append(f"plan:{name}")

        region, created = DeploymentRegion.objects.get_or_create(
            code=opts["region"], defaults={"label": opts["region"].replace("-", " ").title()}
        )
        if created:
            made.append(f"region:{region.code}")

        if not opts["no_server"] and not Server.objects.exists():
            cpu, ram_mb, disk_gb = _machine()
            runner = "local_docker" if shutil.which("docker") else "disabled"
            Server.objects.create(
                name="this-machine", provider="other", region=region.code, hostname_or_ip=opts["server_ip"],
                total_cpu=Decimal(cpu), total_ram_mb=ram_mb, total_disk_gb=disk_gb, command_runner=runner,
            )
            made.append("server:this-machine")

        if opts["admin_email"]:
            User = get_user_model()
            if not User.objects.filter(is_superuser=True).exists():
                password = secrets.token_urlsafe(14)
                User.objects.create_superuser(email=opts["admin_email"], password=password)
                made.append("admin user")
                self.stdout.write(self.style.WARNING(f"Admin login: {opts['admin_email']}  password: {password}"))

        self.stdout.write(self.style.SUCCESS("Created: " + (", ".join(made) if made else "nothing (already set up)")))
