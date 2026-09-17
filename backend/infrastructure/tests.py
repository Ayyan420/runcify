from django.contrib.auth import get_user_model
from django.test import TestCase

from billing.models import Plan, Subscription
from environments.models import Environment
from infrastructure.models import Server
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
