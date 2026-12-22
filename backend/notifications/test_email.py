from unittest.mock import patch

from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from billing.tests import _ProjectFixtureTestCase
from notifications.models import NotificationPreference
from notifications.utils import notify_project, recipients, send_emails, wants_email
from projects.models import ProjectMember


class NotificationEmailTests(_ProjectFixtureTestCase):
    def setUp(self):
        super().setUp()
        self.owner = self.project.workspace.owner

    def _notify(self, kind="backup_failed"):
        return notify_project(self.project, kind, "Backup failed", "It did not finish.")

    def test_owner_is_emailed_by_default_for_a_failure(self):
        n = self._notify()
        with patch("branding.email_delivery.send_platform_email") as send:
            self.assertEqual(send_emails(n.id), 1)
        self.assertEqual(send.call_args.args[0], self.owner.email)
        self.assertIn(self.project.name, send.call_args.args[1])

    def test_kinds_that_billing_already_emails_are_never_sent_twice(self):
        n = self._notify("trial_ending")
        with patch("branding.email_delivery.send_platform_email") as send:
            self.assertEqual(send_emails(n.id), 0)
        send.assert_not_called()

    def test_quiet_kinds_are_off_until_switched_on(self):
        self.assertFalse(wants_email(self.owner, "alert_resolved"))
        NotificationPreference.objects.create(user=self.owner, kind="alert_resolved", email=True)
        self.assertTrue(wants_email(self.owner, "alert_resolved"))

    def test_opting_out_stops_the_email(self):
        NotificationPreference.objects.create(user=self.owner, kind="backup_failed", email=False)
        self.assertEqual(recipients(self.project, "backup_failed"), [])

    def test_admins_get_it_but_testers_do_not_and_billing_viewers_only_get_money_events(self):
        User = get_user_model()
        admin = User.objects.create_user(email="adm@example.com", password="x-Pass-12345")
        tester = User.objects.create_user(email="tst@example.com", password="x-Pass-12345")
        biller = User.objects.create_user(email="bil@example.com", password="x-Pass-12345")
        for u, role in [(admin, "admin"), (tester, "tester"), (biller, "billing_viewer")]:
            ProjectMember.objects.create(project=self.project, user=u, role=role)
        got = {u.email for u in recipients(self.project, "backup_failed")}
        self.assertEqual(got, {self.owner.email, "adm@example.com"})
        money = {u.email for u in recipients(self.project, "payment_received")}
        self.assertIn("bil@example.com", money)

    def test_email_is_queued_only_after_the_transaction_commits(self):
        with patch("notifications.tasks.email_notification.delay") as delay, self.captureOnCommitCallbacks(execute=True):
            n = self._notify()
            delay.assert_not_called()  # still inside the transaction
        delay.assert_called_once_with(str(n.id))

    def test_a_failing_mailbox_does_not_stop_the_others(self):
        User = get_user_model()
        admin = User.objects.create_user(email="adm2@example.com", password="x-Pass-12345")
        ProjectMember.objects.create(project=self.project, user=admin, role="admin")
        n = self._notify()
        calls = []

        def flaky(to, subject, body):
            calls.append(to)
            if to == self.owner.email:
                raise RuntimeError("mailbox full")

        with patch("branding.email_delivery.send_platform_email", side_effect=flaky):
            self.assertEqual(send_emails(n.id), 1)
        self.assertEqual(len(calls), 2)


class PreferenceApiTests(_ProjectFixtureTestCase):
    def setUp(self):
        super().setUp()
        self.client = APIClient()
        self.client.force_authenticate(self.project.workspace.owner)

    def test_lists_every_emailable_kind_with_defaults_and_hides_billing_owned_ones(self):
        rows = {r["kind"]: r["email"] for r in self.client.get("/api/notifications/preferences/").json()}
        self.assertTrue(rows["backup_failed"])
        self.assertFalse(rows["alert_resolved"])
        self.assertNotIn("trial_ending", rows)

    def test_switching_one_off_sticks_and_unknown_kinds_are_refused(self):
        res = self.client.put("/api/notifications/preferences/", {"kind": "backup_failed", "email": False}, format="json")
        self.assertFalse({r["kind"]: r["email"] for r in res.json()}["backup_failed"])
        self.assertEqual(self.client.put("/api/notifications/preferences/", {"kind": "nope", "email": True}, format="json").status_code, 400)
        self.assertEqual(self.client.put("/api/notifications/preferences/", {"kind": "backup_failed", "email": "yes"}, format="json").status_code, 400)
