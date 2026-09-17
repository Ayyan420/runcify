from django.contrib.auth import get_user_model
from django.test import TestCase

from billing.models import Plan
from branding.models import PlatformConfig
from deployment_engine.placement import NoCapacityAvailable, select_server_for_environment
from infrastructure.models import Server
from workspaces.models import Workspace


class DiskAwarePlacementTests(TestCase):
    """
    select_server_for_environment() only ever checked RAM -- a new
    project (or a staging/dev environment added to an existing one) could
    land on a server with zero real disk headroom for plan.storage_gb,
    and nothing stopped placement from pushing a shared server to 100%
    full. Now checks disk too, reserving PlatformConfig.min_free_disk_percent
    of the server's total disk the same way RAM has always been checked.
    """

    def setUp(self):
        self.owner = get_user_model().objects.create_user("owner@example.com", "password12345")
        self.workspace = Workspace.objects.create(name="WS", owner=self.owner)
        self.plan = Plan.objects.create(
            name="Starter", stack="any",
            production_cpu=1, production_ram_mb=1024, production_workers=0,
            staging_cpu=1, staging_ram_mb=1024, storage_gb=20,
            included_staging_count=1, backup_retention_daily=7, backup_retention_weekly=4,
            scheduled_backups_per_day=1, price_monthly_cents=1000, price_annual_cents=10000,
        )

    def _server(self, total_disk_gb, total_ram_mb=16384):
        return Server.objects.create(
            name="shared-1", provider="other", region="local", hostname_or_ip="127.0.0.1",
            total_cpu=8, total_ram_mb=total_ram_mb, total_disk_gb=total_disk_gb, deployment_engine_ref="shared-1",
        )

    def test_server_with_enough_disk_and_reserve_is_selected(self):
        # 100GB total, plan needs 20GB, default 15% reserve = 15GB --
        # 20 + 15 = 35 <= 100, plenty of room.
        server = self._server(total_disk_gb=100)

        selected = select_server_for_environment(self.workspace, self.plan, "production")

        self.assertEqual(selected.id, server.id)

    def test_server_without_enough_disk_after_reserve_is_rejected(self):
        # 25GB total, plan needs 20GB, default 15% reserve = 3.75GB --
        # 20 + 3.75 = 23.75 <= 25 so this actually still fits; shrink further.
        self._server(total_disk_gb=22)  # 20 needed + 3.3 reserve > 22 free

        with self.assertRaises(NoCapacityAvailable):
            select_server_for_environment(self.workspace, self.plan, "production")

    def test_a_lower_reserve_percent_can_let_the_same_server_through(self):
        self._server(total_disk_gb=22)
        platform = PlatformConfig.objects.create(min_free_disk_percent=5)  # 20 needed + 1.1 reserve <= 22

        selected = select_server_for_environment(self.workspace, self.plan, "production")

        self.assertIsNotNone(selected)

    def test_disk_requirement_does_not_affect_ram_only_capacity_errors(self):
        # Server with plenty of disk but not enough RAM must still fail
        # with the existing no-capacity error, not silently pass on disk alone.
        self._server(total_disk_gb=1000, total_ram_mb=512)

        with self.assertRaises(NoCapacityAvailable):
            select_server_for_environment(self.workspace, self.plan, "production")
