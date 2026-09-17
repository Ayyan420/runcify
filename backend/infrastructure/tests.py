from datetime import timedelta
from unittest.mock import Mock, patch

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone

from billing.models import Plan, Subscription
from branding.models import PlatformConfig
from environments.models import Environment
from infrastructure.models import Server, min_free_disk_percent
from notifications.models import Notification
from projects.models import Project
from workspaces.models import Workspace


class ServerStorageCapacityTests(TestCase):
    """
    infrastructure.Server.allocated_storage_gb()/free_disk_gb(): the RAM
    equivalents (allocated_ram_mb/free_ram_mb) already existed and were
    used by billing/views.py's capacity checks -- storage had no such
    method at all, meaning a customer's real disk usage against the
    shared server was never actually tracked anywhere before this.
    """

    def setUp(self):
        self.owner = get_user_model().objects.create_user("owner@example.com", "password12345")
        self.workspace = Workspace.objects.create(name="WS", owner=self.owner)
        self.server = Server.objects.create(
            name="shared-1", provider="other", region="local", hostname_or_ip="127.0.0.1",
            total_cpu=8, total_ram_mb=16384, total_disk_gb=100, deployment_engine_ref="shared-1",
        )
        self.plan = Plan.objects.create(
            name="Starter", stack="any",
            production_cpu=1, production_ram_mb=1024, production_workers=0,
            staging_cpu=1, staging_ram_mb=1024, storage_gb=10,
            included_staging_count=1, backup_retention_daily=7, backup_retention_weekly=4,
            scheduled_backups_per_day=1, price_monthly_cents=1000, price_annual_cents=10000,
        )

    def _project_with_environments(self, extra_storage_gb=0, staging=True):
        project = Project.objects.create(workspace=self.workspace, name="P", stack="node", database="postgres")
        Subscription.objects.create(project=project, plan=self.plan, status="active", extra_storage_gb=extra_storage_gb)
        Environment.objects.create(project=project, kind="production", branch="main", server=self.server)
        if staging:
            Environment.objects.create(project=project, kind="staging", branch="staging", server=self.server)
        return project

    def test_no_environments_means_all_storage_is_free(self):
        self.assertEqual(self.server.allocated_storage_gb(), 0)
        self.assertEqual(self.server.free_disk_gb(), 100)

    def test_each_environment_counts_the_plans_storage_gb(self):
        self._project_with_environments()
        # production (10GB) + staging (10GB) -- no separate staging figure on Plan.
        self.assertEqual(self.server.allocated_storage_gb(), 20)
        self.assertEqual(self.server.free_disk_gb(), 80)

    def test_extra_storage_gb_only_counts_once_against_production(self):
        self._project_with_environments(extra_storage_gb=15)
        # production (10 + 15 extra) + staging (10, no extra) = 35
        self.assertEqual(self.server.allocated_storage_gb(), 35)
        self.assertEqual(self.server.free_disk_gb(), 65)

    def test_stopped_environments_are_excluded(self):
        project = self._project_with_environments(staging=False)
        Environment.objects.filter(project=project, kind="production").update(status="stopped")
        self.assertEqual(self.server.allocated_storage_gb(), 0)

    def test_two_projects_on_the_same_server_both_count(self):
        self._project_with_environments(staging=False)
        self._project_with_environments(staging=False)
        self.assertEqual(self.server.allocated_storage_gb(), 20)

    def test_available_disk_gb_subtracts_the_reserve(self):
        # 100GB total, nothing allocated -- free_disk_gb() is 100, but a
        # 15% reserve should leave only 85 "available" for a new increase.
        self.assertEqual(self.server.available_disk_gb(15), 85)

    def test_available_disk_gb_with_zero_reserve_matches_free_disk_gb(self):
        self._project_with_environments()
        self.assertEqual(self.server.available_disk_gb(0), self.server.free_disk_gb())

    def test_available_disk_gb_can_go_negative_when_already_oversold(self):
        self._project_with_environments()  # allocates 20GB of 100GB
        self.server.total_disk_gb = 22
        self.server.save(update_fields=["total_disk_gb"])
        # free_disk_gb() = 2, reserve at 15% of 22 = 3.3 -- already past it.
        self.assertLess(self.server.available_disk_gb(15), 0)


class MinFreeDiskPercentConfigTests(TestCase):
    def test_defaults_to_15_with_no_platform_config_row(self):
        self.assertEqual(min_free_disk_percent(), 15)

    def test_reads_the_configured_value(self):
        PlatformConfig.objects.create(min_free_disk_percent=25)
        self.assertEqual(min_free_disk_percent(), 25)


class StorageCapacityTaskTests(TestCase):
    """
    infrastructure/tasks.py's check_storage_capacity: before this, nothing
    ever alerted the operator that a shared server was running low, or a
    customer that their own project was nearing its plan's storage quota
    -- both silently accumulated until something actually broke.
    """

    def setUp(self):
        self.owner = get_user_model().objects.create_user("owner@example.com", "password12345")
        self.workspace = Workspace.objects.create(name="WS", owner=self.owner)
        self.plan = Plan.objects.create(
            name="Starter", stack="any",
            production_cpu=1, production_ram_mb=1024, production_workers=0,
            staging_cpu=1, staging_ram_mb=1024, storage_gb=10,
            included_staging_count=1, backup_retention_daily=7, backup_retention_weekly=4,
            scheduled_backups_per_day=1, price_monthly_cents=1000, price_annual_cents=10000,
        )
        self.server = Server.objects.create(
            name="shared-1", provider="other", region="local", hostname_or_ip="127.0.0.1",
            total_cpu=8, total_ram_mb=16384, total_disk_gb=100, deployment_engine_ref="shared-1",
        )
        self.project = Project.objects.create(workspace=self.workspace, name="P", stack="node", database="postgres")
        self.subscription = Subscription.objects.create(project=self.project, plan=self.plan, status="active")
        self.production = Environment.objects.create(project=self.project, kind="production", branch="main", server=self.server)

    def test_low_server_disk_alerts_the_operator_once(self):
        from infrastructure.tasks import check_storage_capacity

        self.server.total_disk_gb = 10  # allocated_storage_gb() will be 10 (production only) -- 0% free
        self.server.save(update_fields=["total_disk_gb"])

        with patch("infrastructure.tasks.alert_operator") as mock_alert, \
             patch("deployment_engine.adapter.get_engine") as mock_get_engine:
            mock_get_engine.return_value.get_metrics.return_value = Mock(disk_used_gb=0)
            check_storage_capacity()

        mock_alert.assert_called_once()
        self.server.refresh_from_db()
        self.assertIsNotNone(self.server.last_capacity_alert_at)

    def test_already_alerted_server_is_not_re_alerted(self):
        from infrastructure.tasks import check_storage_capacity

        self.server.total_disk_gb = 10
        self.server.last_capacity_alert_at = timezone.now() - timedelta(hours=1)
        self.server.save(update_fields=["total_disk_gb", "last_capacity_alert_at"])

        with patch("infrastructure.tasks.alert_operator") as mock_alert, \
             patch("deployment_engine.adapter.get_engine") as mock_get_engine:
            mock_get_engine.return_value.get_metrics.return_value = Mock(disk_used_gb=0)
            check_storage_capacity()

        mock_alert.assert_not_called()

    def test_recovered_server_clears_the_alert_marker(self):
        from infrastructure.tasks import check_storage_capacity

        self.server.last_capacity_alert_at = timezone.now() - timedelta(hours=1)
        self.server.save(update_fields=["last_capacity_alert_at"])  # total_disk_gb=100, plenty free

        with patch("infrastructure.tasks.alert_operator") as mock_alert, \
             patch("deployment_engine.adapter.get_engine") as mock_get_engine:
            mock_get_engine.return_value.get_metrics.return_value = Mock(disk_used_gb=0)
            check_storage_capacity()

        mock_alert.assert_not_called()
        self.server.refresh_from_db()
        self.assertIsNone(self.server.last_capacity_alert_at)

    def test_project_nearing_its_own_quota_gets_a_dashboard_notification(self):
        from infrastructure.tasks import check_storage_capacity

        with patch("deployment_engine.adapter.get_engine") as mock_get_engine:
            mock_get_engine.return_value.get_metrics.return_value = Mock(disk_used_gb=9)  # 90% of 10GB quota
            check_storage_capacity()

        notification = Notification.objects.get(project=self.project, kind="storage_quota_warning")
        self.assertIn("9.0GB", notification.message)

    def test_project_well_under_its_quota_gets_no_notification(self):
        from infrastructure.tasks import check_storage_capacity

        with patch("deployment_engine.adapter.get_engine") as mock_get_engine:
            mock_get_engine.return_value.get_metrics.return_value = Mock(disk_used_gb=1)
            check_storage_capacity()

        self.assertFalse(Notification.objects.filter(project=self.project, kind="storage_quota_warning").exists())

    def test_project_is_not_warned_twice_within_24_hours(self):
        from infrastructure.tasks import check_storage_capacity

        Notification.objects.create(
            project=self.project, kind="storage_quota_warning", severity="warning",
            title="Storage nearing your plan's limit",
        )

        with patch("deployment_engine.adapter.get_engine") as mock_get_engine:
            mock_get_engine.return_value.get_metrics.return_value = Mock(disk_used_gb=9)
            check_storage_capacity()

        self.assertEqual(Notification.objects.filter(project=self.project, kind="storage_quota_warning").count(), 1)

    def test_metrics_unavailable_does_not_crash_or_warn(self):
        from infrastructure.tasks import check_storage_capacity

        with patch("deployment_engine.adapter.get_engine") as mock_get_engine:
            mock_get_engine.return_value.get_metrics.side_effect = RuntimeError("Prometheus unreachable")
            check_storage_capacity()  # must not raise

        self.assertFalse(Notification.objects.filter(project=self.project, kind="storage_quota_warning").exists())

    def test_zero_percent_reserve_disables_the_whole_check(self):
        from infrastructure.tasks import check_storage_capacity

        PlatformConfig.objects.create(min_free_disk_percent=0)
        self.server.total_disk_gb = 10
        self.server.save(update_fields=["total_disk_gb"])

        with patch("infrastructure.tasks.alert_operator") as mock_alert, \
             patch("deployment_engine.adapter.get_engine") as mock_get_engine:
            mock_get_engine.return_value.get_metrics.return_value = Mock(disk_used_gb=9)
            check_storage_capacity()

        mock_alert.assert_not_called()
        self.assertFalse(Notification.objects.filter(project=self.project, kind="storage_quota_warning").exists())
