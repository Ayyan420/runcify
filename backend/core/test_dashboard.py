from django.contrib.auth import get_user_model
from django.test import TestCase


class AdminDashboardTests(TestCase):
    def test_home_renders_and_lists_what_needs_action(self):
        from support.models import Ticket

        staff = get_user_model().objects.create_superuser("root@example.com", "password12345")
        Ticket.objects.create(user=staff, subject="Help", status="open")
        client = self.client
        client.force_login(staff)
        session = client.session
        session["mfa_verified"] = True
        session.save()
        res = client.get("/admin/")
        self.assertEqual(res.status_code, 200)
        self.assertContains(res, "Needs your action")
        self.assertContains(res, "open support tickets")


class SetupChecklistTests(TestCase):
    def test_fresh_install_lists_what_is_missing_with_links(self):
        from core.dashboard import setup_checklist

        items = setup_checklist()
        by_label = {i["label"]: i for i in items}
        self.assertFalse(by_label["Have at least one server to run apps on"]["done"])
        self.assertTrue(by_label["Have at least one server to run apps on"]["url"].startswith("/admin/"))
        self.assertTrue(any(not i["done"] for i in items))

    def test_setup_command_ticks_plans_regions_and_servers(self):
        from django.core.management import call_command

        from core.dashboard import setup_checklist

        call_command("setup_runcify", stdout=__import__("io").StringIO())
        done = {i["label"] for i in setup_checklist() if i["done"]}
        self.assertTrue({"Have at least one plan", "Have at least one region", "Have at least one server to run apps on"} <= done)


class OffServerBackupChecklistTests(TestCase):
    def _item(self):
        from core.dashboard import setup_checklist

        return next(i for i in setup_checklist() if i["label"].startswith("Send backups off this server"))

    def test_local_folder_backups_are_flagged(self):
        from branding.models import PlatformConfig

        PlatformConfig.objects.create(backup_target="local_directory")
        self.assertFalse(self._item()["done"])

    def test_remote_backup_target_ticks_it(self):
        from branding.models import PlatformConfig

        PlatformConfig.objects.create(backup_target="s3")
        self.assertTrue(self._item()["done"])
