from unittest.mock import patch

from django.conf import settings
from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework.test import APIClient

from billing.models import Plan
from branding.models import PlatformConfig, StackConfig
from github_integration.client import GitHubIntegrationError
from infrastructure.models import Server
from projects.models import Project, ProjectMember
from workspaces.models import Workspace


class ProjectCreateRuntimeDatabaseTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user("owner@example.com", "password12345")
        self.workspace = Workspace.objects.create(name="Owner Workspace", owner=self.user)
        self.plan = Plan.objects.create(
            name="Starter",
            stack="any",
            production_cpu=1,
            production_ram_mb=1024,
            production_workers=0,
            staging_cpu=1,
            staging_ram_mb=1024,
            storage_gb=10,
            included_staging_count=1,
            backup_retention_daily=7,
            backup_retention_weekly=4,
            scheduled_backups_per_day=1,
            price_monthly_cents=1000,
            price_annual_cents=10000,
        )
        Server.objects.create(
            name="local-test-server",
            provider="other",
            region="local",
            hostname_or_ip="127.0.0.1",
            total_cpu=4,
            total_ram_mb=8192,
            total_disk_gb=100,
            deployment_engine_ref="coolify-server-test",
        )
        self.client = APIClient()
        self.client.force_authenticate(self.user)

    def _payload(self, **overrides):
        payload = {
            "name": "Node App",
            "stack": "node",
            "stack_version": "node-22",
            "database": "postgres",
            "plan_id": str(self.plan.id),
            "billing_period": "monthly",
            "start_trial": True,
            "installation_id": "manual-test",
            "repo_full_name": "example/node-app",
            "default_branch": "main",
            "staging_branches": ["staging"],
            "repo_source": "imported",
            "runtime_config": {
                "root_directory": "apps/web",
                "install_command": "npm ci",
                "build_command": "npm run build",
                "start_command": "npm run start",
                "app_port": 3000,
                "health_check_path": "/health",
            },
        }
        payload.update(overrides)
        return payload

    def test_create_project_persists_database_and_runtime_config(self):
        res = self.client.post("/api/projects/", self._payload(), format="json")

        self.assertEqual(res.status_code, 201, res.data)
        project = Project.objects.get(id=res.data["id"])
        self.assertEqual(project.database, "postgres")
        self.assertEqual(project.runtime_config.root_directory, "apps/web")
        self.assertEqual(project.runtime_config.install_command, "npm ci")
        self.assertEqual(project.runtime_config.health_check_path, "/health")
        self.assertEqual(project.environments.filter(kind="production").count(), 1)
        self.assertEqual(project.environments.filter(kind="staging").count(), 1)

    def test_redis_is_not_accepted_as_builtin_database(self):
        res = self.client.post("/api/projects/", self._payload(database="redis"), format="json")

        self.assertEqual(res.status_code, 400)
        self.assertIn("database", res.data)

    def test_stack_config_allowed_database_keys_are_enforced(self):
        StackConfig.objects.update_or_create(
            stack="node",
            defaults={
                "label": "Node.js",
                "allowed_database_keys": ["none", "postgres"],
                "default_database_key": "none",
                "is_active": True,
            },
        )

        res = self.client.post("/api/projects/", self._payload(database="mongodb"), format="json")

        self.assertEqual(res.status_code, 400)
        self.assertIn("database", res.data)

    def test_odoo_forces_postgres_and_defaults_filestore(self):
        self.plan.production_cpu = 2
        self.plan.production_ram_mb = 4096
        self.plan.save(update_fields=["production_cpu", "production_ram_mb"])

        res = self.client.post(
            "/api/projects/",
            self._payload(name="Odoo App", stack="odoo", stack_version="18", database="mongodb"),
            format="json",
        )

        self.assertEqual(res.status_code, 201, res.data)
        project = Project.objects.get(id=res.data["id"])
        self.assertEqual(project.database, "postgres")
        self.assertEqual(project.runtime_config.odoo_filestore_path, "/var/lib/odoo/filestore")


class TrialLengthTests(ProjectCreateRuntimeDatabaseTests):
    """
    PlatformConfig.trial_days used to be a real, admin-editable field that
    fed into nothing -- projects/serializers.py had its own hardcoded
    TRIAL_DAYS = 30, so changing the Ops Panel setting silently did
    nothing to real signups. Fixed to read the real config.
    """

    def test_trial_length_comes_from_platform_config(self):
        PlatformConfig.objects.create(trial_days=3)

        from datetime import timedelta

        from django.utils import timezone

        res = self.client.post("/api/projects/", self._payload(name="Trial Length App"), format="json")

        self.assertEqual(res.status_code, 201, res.data)
        project = Project.objects.get(id=res.data["id"])
        expected = timezone.now() + timedelta(days=3)
        self.assertLess(abs((project.subscription.trial_ends_at - expected).total_seconds()), 30)

    def test_registering_without_payment_starts_a_real_trial_subscription(self):
        res = self.client.post("/api/projects/", self._payload(name="No Payment Trial App", start_trial=True), format="json")

        self.assertEqual(res.status_code, 201, res.data)
        project = Project.objects.get(id=res.data["id"])
        self.assertEqual(project.subscription.status, "trialing")
        self.assertIsNotNone(project.subscription.trial_ends_at)
        self.assertEqual(project.subscription.provider_subscription_id, "")
        # a real environment actually gets created and queued to deploy --
        # a trial isn't a placeholder record with nothing behind it.
        self.assertEqual(project.environments.filter(kind="production").count(), 1)


class ProjectDeleteFreesServerCapacityTests(ProjectCreateRuntimeDatabaseTests):
    """
    projects/views.py ProjectDetailView.perform_destroy used to only
    soft-delete the Project row -- it never tore down the real containers
    or freed the capacity Server.free_ram_mb() tracks, so a deleted
    project's RAM stayed "allocated" forever and starved real capacity
    for new projects. This is a regression test for that fix.
    """

    def test_deleting_a_project_tears_down_containers_and_frees_capacity(self):
        res = self.client.post("/api/projects/", self._payload(), format="json")
        project = Project.objects.get(id=res.data["id"])
        server = Server.objects.get(name="local-test-server")
        for env in project.environments.all():
            env.server = server
            env.status = "running"
            env.container_ref = "fake-app-uuid"
            env.save(update_fields=["server", "status", "container_ref"])

        free_before = server.free_ram_mb()

        with patch("deployment_engine.adapter.get_engine") as mock_get_engine:
            res = self._confirmed_delete(project)

        self.assertEqual(res.status_code, 204, res.data if hasattr(res, "data") else res.content)
        self.assertEqual(mock_get_engine.return_value.delete.call_count, project.environments.count())

        project.refresh_from_db()
        self.assertIsNotNone(project.deleted_at)
        for env in project.environments.all():
            self.assertEqual(env.status, "stopped")

        self.assertGreater(server.free_ram_mb(), free_before)

    def test_deleting_a_project_survives_a_broken_engine_call(self):
        """A container already gone / an engine error must never block the
        customer from deleting their own project record."""
        res = self.client.post("/api/projects/", self._payload(), format="json")
        project = Project.objects.get(id=res.data["id"])

        with patch("deployment_engine.adapter.get_engine") as mock_get_engine:
            mock_get_engine.return_value.delete.side_effect = RuntimeError("Coolify unreachable")
            res = self._confirmed_delete(project)

        self.assertEqual(res.status_code, 204)
        project.refresh_from_db()
        self.assertIsNotNone(project.deleted_at)

    def _confirmed_delete(self, project):
        from core.otp import generate_otp

        code = generate_otp("project_delete", str(project.id))
        return self.client.delete(f"/api/projects/{project.id}/", {"project_name": project.name, "code": code}, format="json")

    def test_delete_needs_owner_exact_name_and_emailed_code(self):
        from core.otp import generate_otp

        res = self.client.post("/api/projects/", self._payload(), format="json")
        project = Project.objects.get(id=res.data["id"])
        url = f"/api/projects/{project.id}/"
        self.assertEqual(self.client.delete(url).status_code, 400)  # no name, no code
        code = generate_otp("project_delete", str(project.id))
        self.assertEqual(self.client.delete(url, {"project_name": "wrong", "code": code}, format="json").status_code, 400)
        self.assertEqual(self.client.delete(url, {"project_name": project.name, "code": "000000"}, format="json").status_code, 400)
        project.refresh_from_db()
        self.assertIsNone(project.deleted_at)  # nothing happened yet
        self.assertEqual(self.client.delete(url, {"project_name": f"  {project.name} ", "code": code}, format="json").status_code, 204)

    def test_a_developer_cannot_delete_or_request_deletion(self):
        from django.contrib.auth import get_user_model
        from rest_framework.test import APIClient

        res = self.client.post("/api/projects/", self._payload(), format="json")
        project = Project.objects.get(id=res.data["id"])
        dev = get_user_model().objects.create_user("dev2@example.com", "password12345")
        ProjectMember.objects.create(project=project, user=dev, role="developer")
        c = APIClient(); c.force_authenticate(dev)
        self.assertEqual(c.post(f"/api/projects/{project.id}/delete-request/").status_code, 403)
        self.assertEqual(c.delete(f"/api/projects/{project.id}/", {"project_name": project.name, "code": "1"}, format="json").status_code, 403)

    def test_leave_removes_only_you_and_owner_cannot_leave(self):
        from django.contrib.auth import get_user_model
        from rest_framework.test import APIClient

        res = self.client.post("/api/projects/", self._payload(), format="json")
        project = Project.objects.get(id=res.data["id"])
        dev = get_user_model().objects.create_user("dev3@example.com", "password12345")
        ProjectMember.objects.create(project=project, user=dev, role="developer")
        c = APIClient(); c.force_authenticate(dev)
        self.assertEqual(c.post(f"/api/projects/{project.id}/leave/", {}, format="json").status_code, 400)
        self.assertEqual(c.post(f"/api/projects/{project.id}/leave/", {"confirm": "yes"}, format="json").status_code, 204)
        self.assertEqual(c.get(f"/api/projects/{project.id}/").status_code, 404)  # access is gone
        self.assertEqual(self.client.post(f"/api/projects/{project.id}/leave/", {"confirm": "yes"}, format="json").status_code, 409)


class ProjectCreateGitHubBranchTests(ProjectCreateRuntimeDatabaseTests):
    """
    A real (non-"manual-") GitHub installation must get its staging
    branch(es) actually created on GitHub at first deploy -- not just when
    a staging environment is added later (environments/views.py's
    ProjectStagingEnvironmentCreateView already did this; project creation
    itself didn't, which left a staging Environment pointing at a branch
    that was never pushed).
    """

    def setUp(self):
        super().setUp()
        from github_integration.testing import connected

        connected(self.user, "12345", "acme")

    _fake_head = {"sha": "a" * 40, "message": "test commit", "author": "tester", "url": "https://github.com/acme/real-repo/commit/" + "a" * 40}

    def test_real_installation_creates_staging_branch_on_github(self):
        with patch("projects.serializers.create_branch_from_source") as mock_create_branch, \
                patch("projects.serializers.add_deploy_key") as mock_add_deploy_key, \
                patch("projects.serializers.branch_head", return_value=self._fake_head):
            res = self.client.post(
                "/api/projects/",
                self._payload(installation_id="12345", repo_full_name="acme/real-repo"),
                format="json",
            )

        self.assertEqual(res.status_code, 201, res.data)
        mock_create_branch.assert_called_once_with(
            installation_id="12345", repo_full_name="acme/real-repo", source_branch="main", new_branch="staging",
        )
        # docs/install/04-deployment-engine-setup.md: only called when a
        # Coolify deploy key is actually configured for this environment
        # -- assertion here just confirms the real-installation path
        # reaches it, not that it was skipped.
        if settings.COOLIFY_DEPLOY_PUBLIC_KEY:
            mock_add_deploy_key.assert_called_once()

    def test_manual_installation_skips_github_branch_creation(self):
        with patch("projects.serializers.create_branch_from_source") as mock_create_branch, \
                patch("projects.serializers.add_deploy_key") as mock_add_deploy_key:
            res = self.client.post("/api/projects/", self._payload(), format="json")

        self.assertEqual(res.status_code, 201, res.data)
        mock_create_branch.assert_not_called()
        mock_add_deploy_key.assert_not_called()

    def test_branch_already_existing_on_github_does_not_fail_creation(self):
        with patch("projects.serializers.create_branch_from_source") as mock_create_branch, \
                patch("projects.serializers.add_deploy_key"), \
                patch("projects.serializers.branch_head", return_value=self._fake_head):
            mock_create_branch.side_effect = GitHubIntegrationError("GitHub API error 422: Reference already exists")
            res = self.client.post(
                "/api/projects/",
                self._payload(installation_id="12345", repo_full_name="acme/real-repo"),
                format="json",
            )

        self.assertEqual(res.status_code, 201, res.data)

    def test_other_github_errors_fail_creation_cleanly(self):
        with patch("projects.serializers.create_branch_from_source") as mock_create_branch, \
                patch("projects.serializers.add_deploy_key"):
            mock_create_branch.side_effect = GitHubIntegrationError("GitHub API error 401: Bad credentials")
            res = self.client.post(
                "/api/projects/",
                self._payload(installation_id="12345", repo_full_name="acme/real-repo"),
                format="json",
            )

        self.assertEqual(res.status_code, 400)
        self.assertFalse(Project.objects.filter(name="Node App").exists())

    def test_deploy_key_registration_failure_fails_creation_cleanly(self):
        with patch("projects.serializers.create_branch_from_source"), \
                patch("projects.serializers.add_deploy_key") as mock_add_deploy_key, \
                patch("projects.serializers.settings.COOLIFY_DEPLOY_PUBLIC_KEY", "ssh-ed25519 AAAA test"):
            mock_add_deploy_key.side_effect = GitHubIntegrationError("GitHub API error 404: Not Found")
            res = self.client.post(
                "/api/projects/",
                self._payload(installation_id="12345", repo_full_name="acme/real-repo"),
                format="json",
            )

        self.assertEqual(res.status_code, 400)
        self.assertFalse(Project.objects.filter(name="Node App").exists())


class FirstProjectWorkspaceTests(TestCase):
    def test_an_account_without_a_workspace_gets_one_when_it_creates_its_first_project(self):
        from workspaces.models import Workspace

        user = get_user_model().objects.create_user(email="admin-made@example.com", password="x-Pass-12345")
        self.assertFalse(Workspace.objects.filter(owner=user).exists())
        client = APIClient()
        client.force_authenticate(user)
        res = client.post("/api/projects/", {}, format="json")  # invalid body: only the context is built
        self.assertEqual(res.status_code, 400)
        self.assertTrue(Workspace.objects.filter(owner=user).exists())
        self.assertNotIn("workspace", res.json())
