from io import StringIO

from django.core.management import call_command
from django.test import TestCase

from billing.models import Plan
from infrastructure.models import DeploymentRegion


class SetupRuncifyTests(TestCase):
    def run_cmd(self, *args):
        out = StringIO()
        call_command("setup_runcify", *args, stdout=out)
        return out.getvalue()

    def test_creates_a_usable_catalog_and_priced_plans(self):
        self.run_cmd("--no-server")
        self.assertTrue(Plan.objects.filter(stack="odoo").exists())
        self.assertTrue(DeploymentRegion.objects.filter(code="local").exists())
        self.assertTrue(all(p.price_monthly_cents > 0 for p in Plan.objects.all()))

    def test_second_run_changes_nothing_and_keeps_edited_prices(self):
        self.run_cmd("--no-server")
        plan = Plan.objects.get(name="Pro")
        Plan.objects.filter(pk=plan.pk).update(price_monthly_cents=1)
        count = Plan.objects.count()
        self.assertIn("already set up", self.run_cmd("--no-server"))
        self.assertEqual(Plan.objects.count(), count)
        plan.refresh_from_db()
        self.assertEqual(plan.price_monthly_cents, 1)

    def test_admin_created_once_with_generated_password(self):
        out = self.run_cmd("--no-server", "--admin-email", "a@b.test")
        self.assertIn("password:", out)
        self.assertNotIn("password:", self.run_cmd("--no-server", "--admin-email", "c@d.test"))


class SetupBackupTargetTests(TestCase):
    def test_unconfigured_s3_is_switched_to_a_local_folder(self):
        from io import StringIO

        from django.core.management import call_command

        from branding.models import PlatformConfig

        PlatformConfig.objects.create(backup_target="s3")
        call_command("setup_runcify", stdout=StringIO())
        self.assertEqual(PlatformConfig.objects.get().backup_target, "local_directory")

    def test_fresh_installs_start_on_a_local_folder(self):
        from branding.models import PlatformConfig

        self.assertEqual(PlatformConfig.objects.create().backup_target, "local_directory")
