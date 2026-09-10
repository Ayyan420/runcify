from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework.test import APIClient

from billing.models import Plan
from infrastructure.models import Server
from notifications.models import Notification
from notifications.utils import notify_project
from projects.models import Project
from workspaces.models import Workspace


class _ProjectFixtureTestCase(TestCase):
    """Same real create-project fixture pattern as environments.tests/projects.tests."""

    def setUp(self):
        self.owner = get_user_model().objects.create_user("owner@example.com", "password12345")
        self.other_user = get_user_model().objects.create_user("stranger@example.com", "password12345")
        self.workspace = Workspace.objects.create(name="Owner Workspace", owner=self.owner)
        self.plan = Plan.objects.create(
            name="Starter", stack="any",
            production_cpu=1, production_ram_mb=1024, production_workers=0,
            staging_cpu=1, staging_ram_mb=1024, storage_gb=10,
            included_staging_count=1, backup_retention_daily=7, backup_retention_weekly=4,
            scheduled_backups_per_day=1, price_monthly_cents=1000, price_annual_cents=10000,
        )
        Server.objects.create(
            name="local-test-server", provider="other", region="local", hostname_or_ip="127.0.0.1",
            total_cpu=4, total_ram_mb=8192, total_disk_gb=100, deployment_engine_ref="test-server",
        )
        self.client = APIClient()
        self.client.force_authenticate(self.owner)
        res = self.client.post(
            "/api/projects/",
            {
                "name": "Node App", "stack": "node", "stack_version": "node-22", "database": "postgres",
                "plan_id": str(self.plan.id), "billing_period": "monthly", "start_trial": True,
                "installation_id": "manual-test", "repo_full_name": "example/node-app", "default_branch": "main",
                "staging_branches": ["staging"], "repo_source": "imported",
                "runtime_config": {"start_command": "npm run start", "app_port": 3000, "health_check_path": "/"},
            },
            format="json",
        )
        assert res.status_code == 201, res.data
        self.project = Project.objects.get(id=res.data["id"])


class NotificationAccessTests(_ProjectFixtureTestCase):
    def test_owner_sees_their_projects_notifications(self):
        notify_project(self.project, "backup_failed", "Backup failed")

        res = self.client.get("/api/notifications/")

        self.assertEqual(res.status_code, 200)
        self.assertEqual(len(res.data["results"]), 1)
        self.assertEqual(res.data["results"][0]["title"], "Backup failed")

    def test_a_user_with_no_access_sees_nothing(self):
        notify_project(self.project, "backup_failed", "Backup failed")
        client = APIClient()
        client.force_authenticate(self.other_user)

        res = client.get("/api/notifications/")

        self.assertEqual(res.status_code, 200)
        self.assertEqual(len(res.data["results"]), 0)

    def test_a_user_with_no_access_cannot_mark_it_read(self):
        n = notify_project(self.project, "backup_failed", "Backup failed")
        client = APIClient()
        client.force_authenticate(self.other_user)

        res = client.post(f"/api/notifications/{n.id}/read/")

        self.assertEqual(res.status_code, 404)

    def test_mark_read_and_unread_count(self):
        n1 = notify_project(self.project, "backup_failed", "Backup failed")
        notify_project(self.project, "deployment_failed", "Deploy failed")

        count_res = self.client.get("/api/notifications/unread-count/")
        self.assertEqual(count_res.data["unread_count"], 2)

        read_res = self.client.post(f"/api/notifications/{n1.id}/read/")
        self.assertEqual(read_res.status_code, 200)
        self.assertIsNotNone(read_res.data["read_at"])

        count_res = self.client.get("/api/notifications/unread-count/")
        self.assertEqual(count_res.data["unread_count"], 1)

    def test_mark_all_read(self):
        notify_project(self.project, "backup_failed", "Backup failed")
        notify_project(self.project, "deployment_failed", "Deploy failed")

        res = self.client.post("/api/notifications/read-all/")

        self.assertEqual(res.status_code, 200)
        self.assertEqual(Notification.objects.filter(read_at__isnull=True).count(), 0)


class DeploymentFailureNotificationTests(_ProjectFixtureTestCase):
    def test_a_failed_deployment_notifies_the_project(self):
        from unittest.mock import patch

        from environments.models import Deployment, Environment
        from environments.tasks import run_deployment

        env = Environment.objects.get(project=self.project, kind="production")
        deployment = Deployment.objects.create(environment=env, git_commit_sha="a" * 40, triggered_by="manual")

        with patch("environments.tasks.get_engine") as mock_get_engine:
            mock_get_engine.return_value.deploy.side_effect = RuntimeError("boom")
            run_deployment(deployment.id)

        notification = Notification.objects.get(project=self.project, kind="deployment_failed")
        self.assertIn("boom", notification.message)
        self.assertEqual(notification.severity, "critical")


class TrialReminderTests(_ProjectFixtureTestCase):
    def test_reminder_sent_at_configured_days_remaining(self):
        from datetime import timedelta

        from django.utils import timezone

        from billing.tasks import _reminder_emails

        sub = self.project.subscription
        sub.trial_ends_at = timezone.now() + timedelta(days=7, hours=1)
        sub.save(update_fields=["trial_ends_at"])

        _reminder_emails()

        notification = Notification.objects.get(project=self.project, kind="trial_ending")
        self.assertIn("7 day", notification.title)

    def test_reminder_not_sent_twice_the_same_day(self):
        from datetime import timedelta

        from django.utils import timezone

        from billing.tasks import _reminder_emails

        sub = self.project.subscription
        sub.trial_ends_at = timezone.now() + timedelta(days=1, hours=1)
        sub.save(update_fields=["trial_ends_at"])

        _reminder_emails()
        _reminder_emails()

        self.assertEqual(Notification.objects.filter(project=self.project, kind="trial_ending").count(), 1)

    def test_no_reminder_outside_configured_days(self):
        from datetime import timedelta

        from django.utils import timezone

        from billing.tasks import _reminder_emails

        sub = self.project.subscription
        sub.trial_ends_at = timezone.now() + timedelta(days=10, hours=1)
        sub.save(update_fields=["trial_ends_at"])

        _reminder_emails()

        self.assertFalse(Notification.objects.filter(project=self.project, kind="trial_ending").exists())


class PastDueNotificationTests(_ProjectFixtureTestCase):
    def test_payment_failed_webhook_notifies_the_project(self):
        from billing.models import Subscription
        from billing.providers.base import ProviderEvent
        from billing.webhooks import PaymentWebhookView

        sub = self.project.subscription
        sub.status = "active"
        sub.provider_subscription_id = "sub_test123"
        sub.save(update_fields=["status", "provider_subscription_id"])

        event = ProviderEvent(
            event_id="evt_test1", event_type="payment_failed",
            provider_subscription_id="sub_test123", raw={}, amount_cents=1000,
        )
        PaymentWebhookView()._on_payment_failed(sub, event)

        sub.refresh_from_db()
        self.assertEqual(sub.status, "past_due")
        notification = Notification.objects.get(project=self.project, kind="subscription_past_due")
        self.assertEqual(notification.severity, "critical")
