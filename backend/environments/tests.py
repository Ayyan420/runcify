from datetime import datetime, timedelta, timezone
from unittest.mock import Mock, patch

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from billing.models import Plan
from deployment_engine.database_backups import dump_database, restore_database
from deployment_engine.loki import LokiClient
from deployment_engine.prometheus import PrometheusClient
from environments.models import BackupRecord, Deployment, Domain, Environment
from infrastructure.models import DeploymentRegion, Server
from projects.models import Project
from workspaces.models import Workspace


class DatabaseBackupEnvelopeTests(TestCase):
    def test_none_database_backup_round_trips_without_external_tools(self):
        payload = dump_database("none", "")
        restore_database("none", "", payload)
        self.assertIn(b'"database": "none"', payload)


class MetricsClientTests(TestCase):
    @override_settings()
    @patch("deployment_engine.prometheus.config")
    @patch("deployment_engine.prometheus.requests.get")
    def test_prometheus_metrics_uses_runcify_labels(self, mock_get, mock_config):
        def fake_config(key, default="", cast=None):
            values = {"PROMETHEUS_URL": "http://prometheus:9090", "PROMETHEUS_TOKEN": "", "PROMETHEUS_TIMEOUT_SECONDS": 10}
            value = values.get(key, default)
            return cast(value) if cast else value

        mock_config.side_effect = fake_config
        mock_get.return_value = Mock(
            status_code=200,
            json=lambda: {"status": "success", "data": {"result": []}},
            raise_for_status=lambda: None,
        )
        env = Mock(id="env-1", project_id="project-1", kind="production", container_ref="")
        env.project.subscription = None

        PrometheusClient().metrics(env)

        queries = [call.kwargs["params"]["query"] for call in mock_get.call_args_list]
        self.assertTrue(any('container_label_runcify_environment_id="env-1"' in query for query in queries))
        self.assertTrue(any('runcify_environment_id="env-1"' in query for query in queries))

    @override_settings()
    @patch("deployment_engine.prometheus.config")
    @patch("deployment_engine.prometheus.requests.get")
    def test_prometheus_metrics_prefers_coolify_name_label_when_container_ref_is_set(self, mock_get, mock_config):
        """
        deployment_engine/coolify_engine.py's "custom_labels" field is
        never actually applied to the real running container (confirmed
        against a real Coolify instance) -- only Coolify's own
        "coolify.name" label, keyed on the application uuid stored as
        environment.container_ref, reliably identifies which container is
        which. The runcify.* label selector is a dead fallback for any
        environment that has actually been deployed through Coolify.
        """

        def fake_config(key, default="", cast=None):
            values = {"PROMETHEUS_URL": "http://prometheus:9090", "PROMETHEUS_TOKEN": "", "PROMETHEUS_TIMEOUT_SECONDS": 10}
            value = values.get(key, default)
            return cast(value) if cast else value

        mock_config.side_effect = fake_config
        mock_get.return_value = Mock(
            status_code=200,
            json=lambda: {"status": "success", "data": {"result": []}},
            raise_for_status=lambda: None,
        )
        env = Mock(id="env-1", project_id="project-1", kind="production", container_ref="app-uuid-123")
        env.project.subscription = None

        PrometheusClient().metrics(env)

        queries = [call.kwargs["params"]["query"] for call in mock_get.call_args_list]
        self.assertTrue(any('container_label_coolify_name="app-uuid-123"' in query for query in queries))
        # _app_selector() (app-level request/response metrics, a separate,
        # unaffected code path) legitimately still uses runcify_* labels --
        # only the container-level (cAdvisor) selector changes here.
        self.assertFalse(any("container_label_runcify_environment_id" in query for query in queries))

    @patch("deployment_engine.loki.config")
    @patch("deployment_engine.loki.requests.get")
    def test_loki_query_uses_runcify_labels(self, mock_get, mock_config):
        def fake_config(key, default="", cast=None):
            values = {"LOKI_URL": "http://loki:3100", "LOKI_TOKEN": "", "LOKI_TIMEOUT_SECONDS": 10}
            value = values.get(key, default)
            return cast(value) if cast else value

        mock_config.side_effect = fake_config
        mock_get.return_value = Mock(
            status_code=200,
            json=lambda: {"status": "success", "data": {"result": []}},
            raise_for_status=lambda: None,
        )
        env = Mock(id="env-1", project_id="project-1")

        LokiClient().query_range(env, datetime.now(timezone.utc))

        query = mock_get.call_args.kwargs["params"]["query"]
        self.assertIn('runcify_environment_id="env-1"', query)
        self.assertIn('runcify_project_id="project-1"', query)


class _ProjectFixtureTestCase(TestCase):
    """Creates a real project (production + staging environments, a
    trialing subscription) through the actual create-project API, the
    same fixture pattern projects/tests.py uses, against the `fake`
    deployment engine so no live infrastructure is needed."""

    def setUp(self):
        self.owner = get_user_model().objects.create_user("owner@example.com", "password12345")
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
        self.production = self.project.environments.get(kind="production")
        self.staging = self.project.environments.get(kind="staging")


class OdooDockerfileCommitTests(TestCase):
    """
    environments/odoo_tasks.py's run_odoo_deployment: the auto-committed
    Dockerfile (github_integration.client.ensure_dockerfile) used to be
    written using ProjectRuntimeConfig.build_context (default ".") while
    deployment_engine/coolify_engine.py tells Coolify to build from
    root_directory -- for any Odoo project actually using a subdirectory
    (a real, live-tested case this session), the Dockerfile landed at the
    repo root while Coolify looked for it inside root_directory, and the
    real build failed with "open Dockerfile: no such file or directory".
    Verified live end-to-end against a real GitHub repo and a real Odoo
    18 deploy (HTTP 200 from /web/login) after this fix.
    """

    def setUp(self):
        self.owner = get_user_model().objects.create_user("owner@example.com", "password12345")
        self.workspace = Workspace.objects.create(name="Owner Workspace", owner=self.owner)
        self.plan = Plan.objects.create(
            name="Odoo Plan", stack="odoo",
            production_cpu=2, production_ram_mb=4096, production_workers=0,
            staging_cpu=1, staging_ram_mb=2048, storage_gb=20,
            included_staging_count=1, backup_retention_daily=7, backup_retention_weekly=4,
            scheduled_backups_per_day=1, price_monthly_cents=5000, price_annual_cents=50000,
        )
        Server.objects.create(
            name="local-test-server", provider="other", region="local", hostname_or_ip="127.0.0.1",
            total_cpu=8, total_ram_mb=16384, total_disk_gb=200, deployment_engine_ref="test-server",
        )
        self.client = APIClient()
        self.client.force_authenticate(self.owner)
        with patch("projects.serializers.create_branch_from_source"), patch("projects.serializers.add_deploy_key"):
            res = self.client.post(
                "/api/projects/",
                {
                    "name": "Odoo App", "stack": "odoo", "stack_version": "18", "database": "postgres",
                    "plan_id": str(self.plan.id), "billing_period": "monthly", "start_trial": True,
                    "installation_id": "real-install-1", "repo_full_name": "acme/odoo-addons", "default_branch": "main",
                    "staging_branches": [], "repo_source": "imported",
                    "runtime_config": {"root_directory": "addons", "app_port": 8069, "health_check_path": "/web/login"},
                },
                format="json",
            )
        assert res.status_code == 201, res.data
        self.project = Project.objects.get(id=res.data["id"])
        self.production = self.project.environments.get(kind="production")

    def test_dockerfile_is_committed_under_root_directory_not_build_context(self):
        from environments.odoo_tasks import run_odoo_deployment

        deployment = Deployment.objects.create(environment=self.production, git_commit_sha="a" * 40, triggered_by="manual")

        with patch("environments.odoo_tasks.ensure_dockerfile") as mock_ensure, \
             patch("environments.odoo_tasks.get_engine") as mock_get_engine:
            mock_ensure.return_value = None  # short-circuit: pretend it already exists
            mock_get_engine.return_value.deploy.side_effect = RuntimeError("stop here -- only the dockerfile path matters")
            run_odoo_deployment(deployment.id)

        mock_ensure.assert_called_once()
        self.assertEqual(mock_ensure.call_args.kwargs["path"], "addons")  # root_directory, not build_context's "."


class ExtraRamAppliesToRealContainerLimitTests(_ProjectFixtureTestCase):
    """
    billing.Subscription.extra_ram_gb is a real, billed add-on (billing/
    tasks.py's nightly overage billing charges for it every period) --
    but deployment_engine/coolify_engine.py's _memory_limit() used to
    ignore it completely, computing the container's real memory limit
    from plan.production_ram_mb alone. A customer (or operator, via
    Django Admin) could have extra RAM billed for months without their
    production container ever actually receiving it.
    """

    def test_production_memory_limit_includes_extra_ram_gb(self):
        from deployment_engine.coolify_engine import _memory_limit

        self.project.subscription.extra_ram_gb = 2
        self.project.subscription.save(update_fields=["extra_ram_gb"])
        self.production.refresh_from_db()

        self.assertEqual(_memory_limit(self.production), f"{self.plan.production_ram_mb + 2048}m")

    def test_staging_memory_limit_is_unaffected_by_extra_ram_gb(self):
        """extra_ram_gb is a production-tier add-on, same as extra_staging_count."""
        from deployment_engine.coolify_engine import _memory_limit

        self.project.subscription.extra_ram_gb = 2
        self.project.subscription.save(update_fields=["extra_ram_gb"])
        self.staging.refresh_from_db()

        self.assertEqual(_memory_limit(self.staging), f"{self.plan.staging_ram_mb}m")

    def test_no_extra_ram_means_unchanged_behavior(self):
        from deployment_engine.coolify_engine import _memory_limit

        self.assertEqual(_memory_limit(self.production), f"{self.plan.production_ram_mb}m")


class SubscriptionLockTests(_ProjectFixtureTestCase):
    """
    A suspended/expired/cancelled project used to still let a customer
    redeploy, create new staging/development environments, promote, or
    merge branches -- billing/tasks.py stopping the running containers
    once at the moment of suspension did nothing to stop new
    infrastructure work being triggered immediately afterward. "Suspended"
    now actually blocks it at the API level. past_due/grace deliberately
    stay unlocked -- matching this project's own "grace period, not
    immediate lockout" design.
    """

    def _lock(self, status="suspended"):
        self.project.subscription.status = status
        self.project.subscription.save(update_fields=["status"])

    def test_suspended_project_cannot_redeploy(self):
        self._lock("suspended")
        res = self.client.post(f"/api/environments/{self.production.id}/deploy/")
        self.assertEqual(res.status_code, 402)
        self.assertEqual(res.json()["error"]["code"], "subscription_locked")

    def test_expired_project_cannot_create_a_staging_environment(self):
        self._lock("expired")
        res = self.client.post(f"/api/projects/{self.project.id}/environments/staging/", {"branch": "uat"}, format="json")
        self.assertEqual(res.status_code, 402)

    def test_cancelled_project_cannot_create_a_development_environment(self):
        self._lock("cancelled")
        res = self.client.post(
            f"/api/projects/{self.project.id}/environments/development/",
            {"branch": "feature/x", "source_branch": "main"},
            format="json",
        )
        self.assertEqual(res.status_code, 402)

    def test_suspended_project_cannot_refresh_staging(self):
        self._lock("suspended")
        res = self.client.post(f"/api/environments/{self.staging.id}/refresh-from-production/")
        self.assertEqual(res.status_code, 402)

    def test_suspended_project_cannot_promote_a_branch(self):
        self._lock("suspended")
        res = self.client.post(f"/api/environments/{self.staging.id}/move/", {"to_kind": "development"}, format="json")
        self.assertEqual(res.status_code, 402)

    def test_past_due_project_can_still_redeploy(self):
        """past_due/grace are deliberately not locked -- only the
        terminal non-paying states are."""
        self._lock("past_due")
        res = self.client.post(f"/api/environments/{self.production.id}/deploy/")
        self.assertNotEqual(res.status_code, 402)

    def test_trialing_project_is_unaffected(self):
        res = self.client.post(f"/api/environments/{self.production.id}/deploy/")
        self.assertNotEqual(res.status_code, 402)

    def test_suspended_project_cannot_create_a_manual_backup(self):
        self._lock("suspended")
        res = self.client.post(f"/api/environments/{self.production.id}/backups/", "{}", content_type="application/json")
        self.assertEqual(res.status_code, 403)
        self.assertEqual(res.json()["error"]["code"], "subscription_locked")

    def test_suspended_project_cannot_restore_to_staging(self):
        res = self.client.post(f"/api/environments/{self.production.id}/backups/", "{}", content_type="application/json")
        backup_id = res.json()["id"]
        self._lock("suspended")

        res = self.client.post(
            f"/api/environments/backups/{backup_id}/restore-to-staging/",
            {"target_environment_id": str(self.staging.id)},
            format="json",
        )
        self.assertEqual(res.status_code, 402)

    def test_suspended_project_cannot_request_a_production_restore(self):
        res = self.client.post(f"/api/environments/{self.production.id}/backups/", "{}", content_type="application/json")
        backup_id = res.json()["id"]
        self._lock("suspended")

        res = self.client.post(
            f"/api/environments/backups/{backup_id}/restore-to-production/request/",
            {"target_environment_id": str(self.production.id)},
            format="json",
        )
        self.assertEqual(res.status_code, 402)

    def test_suspended_project_cannot_get_a_shell_ticket(self):
        self._lock("suspended")
        res = self.client.post(f"/api/environments/{self.production.id}/shell/ticket/")
        self.assertEqual(res.status_code, 403)

    def test_suspended_project_shell_connect_info_reports_unauthorized(self):
        self._lock("suspended")
        res = self.client.get(f"/api/environments/{self.production.id}/shell/connect/")
        self.assertEqual(res.status_code, 200)
        self.assertFalse(res.json()["authorized"])
        self.assertIn("suspended", res.json()["reason"].lower())


class DomainSSLUploadTests(_ProjectFixtureTestCase):
    FAKE_CERT = "-----BEGIN CERTIFICATE-----\nMIIBfake\n-----END CERTIFICATE-----"
    FAKE_KEY = "-----BEGIN PRIVATE KEY-----\nMIIBfake\n-----END PRIVATE KEY-----"

    def setUp(self):
        super().setUp()
        res = self.client.post(
            f"/api/environments/{self.production.id}/domains/", {"hostname": "shop.example.com"}, format="json"
        )
        assert res.status_code == 201, res.data
        self.domain = Domain.objects.get(id=res.data["id"])

    def test_upload_switches_domain_to_custom_ssl(self):
        res = self.client.post(
            f"/api/environments/{self.production.id}/domains/{self.domain.id}/ssl/",
            {"certificate_pem": self.FAKE_CERT, "private_key_pem": self.FAKE_KEY},
            format="json",
        )
        self.assertEqual(res.status_code, 200, res.data)
        self.domain.refresh_from_db()
        self.assertEqual(self.domain.ssl_source, "custom")
        self.assertEqual(self.domain.ssl_status, "active")
        self.assertEqual(self.domain.custom_certificate_pem, self.FAKE_CERT)
        self.assertIsNotNone(self.domain.custom_ssl_uploaded_at)
        # Never echoed back over the API.
        self.assertNotIn("custom_certificate_pem", res.data)
        self.assertNotIn("custom_private_key_pem", res.data)

    def test_upload_rejects_non_pem_content(self):
        res = self.client.post(
            f"/api/environments/{self.production.id}/domains/{self.domain.id}/ssl/",
            {"certificate_pem": "not a cert", "private_key_pem": self.FAKE_KEY},
            format="json",
        )
        self.assertEqual(res.status_code, 400)

    def test_upload_rejected_for_default_subdomain(self):
        default_domain = self.production.domains.get(kind="default_subdomain")
        res = self.client.post(
            f"/api/environments/{self.production.id}/domains/{default_domain.id}/ssl/",
            {"certificate_pem": self.FAKE_CERT, "private_key_pem": self.FAKE_KEY},
            format="json",
        )
        self.assertEqual(res.status_code, 400)
        self.assertEqual(res.json()["error"]["code"], "not_custom_domain")

    def test_reset_drops_uploaded_certificate(self):
        self.client.post(
            f"/api/environments/{self.production.id}/domains/{self.domain.id}/ssl/",
            {"certificate_pem": self.FAKE_CERT, "private_key_pem": self.FAKE_KEY},
            format="json",
        )
        res = self.client.post(f"/api/environments/{self.production.id}/domains/{self.domain.id}/ssl/reset/")
        self.assertEqual(res.status_code, 200)
        self.domain.refresh_from_db()
        self.assertEqual(self.domain.ssl_source, "auto")
        self.assertEqual(self.domain.custom_certificate_pem, "")


class RestoreToProductionOTPTests(_ProjectFixtureTestCase):
    def setUp(self):
        super().setUp()
        res = self.client.post(f"/api/environments/{self.production.id}/backups/", "{}", content_type="application/json")
        assert res.status_code == 201, res.data
        self.backup = BackupRecord.objects.get(id=res.data["id"])

    def tearDown(self):
        cache.clear()

    def _request_otp(self):
        return self.client.post(
            f"/api/environments/backups/{self.backup.id}/restore-to-production/request/",
            {"target_environment_id": str(self.production.id)},
            format="json",
        )

    def test_request_sends_code_to_workspace_owner(self):
        res = self._request_otp()
        self.assertEqual(res.status_code, 200, res.data)
        self.assertEqual(res.json()["sent_to"], self.owner.email)
        code = cache.get(f"otp:restore_to_production:{self.backup.id}:{self.production.id}:code")
        self.assertIsNotNone(code)

    def test_confirm_without_request_fails(self):
        res = self.client.post(
            f"/api/environments/backups/{self.backup.id}/restore-to-production/confirm/",
            {"target_environment_id": str(self.production.id), "code": "123456"},
            format="json",
        )
        self.assertEqual(res.status_code, 400)
        self.assertEqual(res.json()["error"]["code"], "invalid_code")

    def test_confirm_with_correct_code_restores(self):
        self._request_otp()
        code = cache.get(f"otp:restore_to_production:{self.backup.id}:{self.production.id}:code")

        res = self.client.post(
            f"/api/environments/backups/{self.backup.id}/restore-to-production/confirm/",
            {"target_environment_id": str(self.production.id), "code": code},
            format="json",
        )
        self.assertEqual(res.status_code, 200, res.data)
        self.assertTrue(res.json()["restored"])
        self.production.refresh_from_db()
        self.assertEqual(self.production.status, "running")

    def test_confirm_code_cannot_be_reused(self):
        self._request_otp()
        code = cache.get(f"otp:restore_to_production:{self.backup.id}:{self.production.id}:code")
        payload = {"target_environment_id": str(self.production.id), "code": code}

        first = self.client.post(f"/api/environments/backups/{self.backup.id}/restore-to-production/confirm/", payload, format="json")
        self.assertEqual(first.status_code, 200)

        second = self.client.post(f"/api/environments/backups/{self.backup.id}/restore-to-production/confirm/", payload, format="json")
        self.assertEqual(second.status_code, 400)

    def test_developer_cannot_request_production_restore(self):
        from projects.models import ProjectMember

        developer = get_user_model().objects.create_user("dev@example.com", "password12345")
        ProjectMember.objects.create(project=self.project, user=developer, role="developer")
        client = APIClient()
        client.force_authenticate(developer)

        res = client.post(
            f"/api/environments/backups/{self.backup.id}/restore-to-production/request/",
            {"target_environment_id": str(self.production.id)},
            format="json",
        )
        self.assertEqual(res.status_code, 403)


class BranchMergeStrategyTests(_ProjectFixtureTestCase):
    def test_rebase_strategy_is_accepted_but_requires_real_github(self):
        # This fixture's installation_id is "manual-test" (no real GitHub
        # repo), so both strategies correctly fail at the "connect GitHub
        # first" gate rather than a validation error -- proving the
        # strategy param itself is accepted and plumbed through.
        res = self.client.post(
            f"/api/environments/{self.staging.id}/merge/",
            {"target_environment_id": str(self.production.id), "strategy": "rebase"},
            format="json",
        )
        self.assertEqual(res.status_code, 409)
        self.assertEqual(res.json()["error"]["code"], "github_not_connected")

    def test_invalid_strategy_rejected(self):
        res = self.client.post(
            f"/api/environments/{self.staging.id}/merge/",
            {"target_environment_id": str(self.production.id), "strategy": "squash"},
            format="json",
        )
        self.assertEqual(res.status_code, 400)
        self.assertEqual(res.json()["error"]["code"], "invalid_strategy")


class AddStagingEnvironmentGitHubBranchTests(TestCase):
    """
    POST /projects/{id}/environments/staging/ on an *existing* project --
    unlike ProjectCreateSerializer (projects/serializers.py), this view
    didn't treat GitHub's "branch already exists" as a non-fatal, reuse-it
    case. That's a real, reachable state: this same request failing at a
    *later* step (the pre-migration backup seeded into the new staging
    environment) after already creating the branch on GitHub leaves a
    retry with nothing to do but hit "already exists" on the branch it
    created moments earlier.
    """

    def setUp(self):
        self.owner = get_user_model().objects.create_user("owner@example.com", "password12345")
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
        with patch("projects.serializers.create_branch_from_source"), patch("projects.serializers.add_deploy_key"):
            res = self.client.post(
                "/api/projects/",
                {
                    "name": "Node App", "stack": "node", "stack_version": "node-22", "database": "postgres",
                    "plan_id": str(self.plan.id), "billing_period": "monthly", "start_trial": True,
                    "installation_id": "12345", "repo_full_name": "acme/real-repo", "default_branch": "main",
                    "staging_branches": [], "repo_source": "imported",
                    "runtime_config": {"start_command": "npm run start", "app_port": 3000, "health_check_path": "/"},
                },
                format="json",
            )
        assert res.status_code == 201, res.data
        self.project = Project.objects.get(id=res.data["id"])

    def test_branch_already_existing_reuses_it_instead_of_failing(self):
        with patch("environments.views.create_branch_from_source") as mock_create_branch:
            from github_integration.client import GitHubIntegrationError

            mock_create_branch.side_effect = GitHubIntegrationError("GitHub API error 422: Reference already exists")
            res = self.client.post(
                f"/api/projects/{self.project.id}/environments/staging/",
                {"branch": "staging"},
                format="json",
            )

        self.assertEqual(res.status_code, 201, res.data)
        self.assertTrue(Environment.objects.filter(project=self.project, branch="staging", kind="staging").exists())

    def test_other_github_errors_still_fail(self):
        with patch("environments.views.create_branch_from_source") as mock_create_branch:
            from github_integration.client import GitHubIntegrationError

            mock_create_branch.side_effect = GitHubIntegrationError("GitHub API error 401: Bad credentials")
            res = self.client.post(
                f"/api/projects/{self.project.id}/environments/staging/",
                {"branch": "staging"},
                format="json",
            )

        self.assertEqual(res.status_code, 503)
        self.assertEqual(res.json()["error"]["code"], "github_branch_create_failed")
        self.assertFalse(Environment.objects.filter(project=self.project, branch="staging", kind="staging").exists())


class AddedEnvironmentsStayInProjectRegionTests(TestCase):
    """
    select_server_for_environment() at project-creation time was always
    given the region the customer picked (projects/serializers.py). But
    adding a staging or development environment to an *existing* project
    later called it with no region at all -- meaning a staging/dev
    environment could silently land in a totally different region than
    the project's own production environment, purely because that other
    region's shared server happened to have more free RAM. Fixed via
    _project_region(project), which derives the region from production's
    own server.
    """

    def setUp(self):
        self.owner = get_user_model().objects.create_user("owner@example.com", "password12345")
        self.workspace = Workspace.objects.create(name="Owner Workspace", owner=self.owner)
        self.plan = Plan.objects.create(
            name="Starter", stack="any",
            production_cpu=1, production_ram_mb=1024, production_workers=0,
            staging_cpu=1, staging_ram_mb=1024, storage_gb=10,
            included_staging_count=1, backup_retention_daily=7, backup_retention_weekly=4,
            scheduled_backups_per_day=1, price_monthly_cents=1000, price_annual_cents=10000,
        )
        # eu-server is where production will land, deliberately given
        # LESS free RAM than asia-server so a region-blind placement call
        # would prefer asia-server instead -- proving the fix actually
        # constrains the search rather than coincidentally picking right.
        Server.objects.create(
            name="eu-server", provider="other", region="eu", hostname_or_ip="127.0.0.1",
            total_cpu=4, total_ram_mb=2048, total_disk_gb=100, deployment_engine_ref="eu-server",
        )
        Server.objects.create(
            name="asia-server", provider="other", region="asia", hostname_or_ip="127.0.0.2",
            total_cpu=8, total_ram_mb=16384, total_disk_gb=200, deployment_engine_ref="asia-server",
        )
        DeploymentRegion.objects.create(code="eu", label="Europe", is_active=True)
        self.client = APIClient()
        self.client.force_authenticate(self.owner)
        with patch("projects.serializers.create_branch_from_source"), patch("projects.serializers.add_deploy_key"):
            res = self.client.post(
                "/api/projects/",
                {
                    "name": "Node App", "stack": "node", "stack_version": "node-22", "database": "postgres",
                    "plan_id": str(self.plan.id), "billing_period": "monthly", "start_trial": True,
                    "installation_id": "12345", "repo_full_name": "acme/real-repo", "default_branch": "main",
                    "staging_branches": [], "repo_source": "imported", "region": "eu",
                    "runtime_config": {"start_command": "npm run start", "app_port": 3000, "health_check_path": "/"},
                },
                format="json",
            )
        assert res.status_code == 201, res.data
        self.project = Project.objects.get(id=res.data["id"])
        production = self.project.environments.get(kind="production")
        assert production.server.region == "eu", production.server.region

    def test_adding_a_staging_environment_stays_in_productions_region(self):
        with patch("environments.views.create_branch_from_source"):
            res = self.client.post(
                f"/api/projects/{self.project.id}/environments/staging/",
                {"branch": "staging"},
                format="json",
            )

        self.assertEqual(res.status_code, 201, res.data)
        env = Environment.objects.get(project=self.project, kind="staging")
        self.assertEqual(env.server.region, "eu")

    def test_adding_a_development_environment_stays_in_productions_region(self):
        with patch("environments.views.create_branch_from_source"):
            res = self.client.post(
                f"/api/projects/{self.project.id}/environments/development/",
                {"branch": "feature/x", "source_branch": "main"},
                format="json",
            )

        self.assertEqual(res.status_code, 201, res.data)
        env = Environment.objects.get(project=self.project, kind="development")
        self.assertEqual(env.server.region, "eu")


class ScheduledBackupPruningTests(_ProjectFixtureTestCase):
    """
    Plan.backup_retention_daily used to be admin-editable and shown in the
    plan payload but never actually enforced -- scheduled backups
    accumulated in storage forever. environments.tasks._prune_scheduled_backups
    (called every run_scheduled_backups cycle) now deletes scheduled
    backups beyond that count, oldest first.
    """

    def setUp(self):
        super().setUp()
        self.plan.backup_retention_daily = 2
        self.plan.scheduled_backups_per_day = 0  # isolate pruning from "take a new backup" for this test
        self.plan.save(update_fields=["backup_retention_daily", "scheduled_backups_per_day"])
        # The fixture's project-creation deploy runs via Celery .delay(),
        # which never actually executes inside a plain TestCase (no
        # eager-mode setting) -- the environment is left in "provisioning"
        # forever from the test's point of view. run_scheduled_backups only
        # considers status="running" environments, same as production.
        self.production.status = "running"
        self.production.save(update_fields=["status"])

    def _make_backup(self, kind="scheduled"):
        return BackupRecord.objects.create(
            environment=self.production, kind=kind, storage_key=f"/tmp/does-not-exist-{Environment.objects.count()}",
            size_bytes=10, checksum="x",
        )

    def test_keeps_only_the_most_recent_n_scheduled_backups(self):
        from environments.tasks import run_scheduled_backups

        backups = [self._make_backup() for _ in range(5)]
        # created_at is auto_now_add -- stagger them explicitly so "most
        # recent" is deterministic instead of all sharing one timestamp.
        for i, backup in enumerate(backups):
            BackupRecord.objects.filter(id=backup.id).update(created_at=datetime(2026, 1, i + 1, tzinfo=timezone.utc))

        run_scheduled_backups()

        remaining = set(BackupRecord.objects.filter(environment=self.production, kind="scheduled").values_list("id", flat=True))
        self.assertEqual(remaining, {backups[-1].id, backups[-2].id})

    def test_manual_and_pre_migration_backups_are_never_pruned(self):
        from environments.tasks import run_scheduled_backups

        manual = self._make_backup(kind="manual")
        pre_migration = self._make_backup(kind="pre_migration")
        scheduled = [self._make_backup() for _ in range(4)]
        for i, backup in enumerate(scheduled):
            BackupRecord.objects.filter(id=backup.id).update(created_at=datetime(2026, 1, i + 1, tzinfo=timezone.utc))

        run_scheduled_backups()

        self.assertTrue(BackupRecord.objects.filter(id=manual.id).exists())
        self.assertTrue(BackupRecord.objects.filter(id=pre_migration.id).exists())
        self.assertEqual(BackupRecord.objects.filter(environment=self.production, kind="scheduled").count(), 2)

    def test_zero_retention_keeps_everything(self):
        from environments.tasks import run_scheduled_backups

        self.plan.backup_retention_daily = 0
        self.plan.backup_retention_weekly = 0
        self.plan.save(update_fields=["backup_retention_daily", "backup_retention_weekly"])
        for _ in range(3):
            self._make_backup()

        run_scheduled_backups()

        self.assertEqual(BackupRecord.objects.filter(environment=self.production, kind="scheduled").count(), 3)

    def test_weekly_marker_survives_after_aging_out_of_daily_window(self):
        """
        The actual point of a weekly tier: a marked backup from weeks ago
        must survive even though it's long gone from the "most recent N
        daily" window, as long as backup_retention_weekly still counts it.
        """
        from environments.tasks import run_scheduled_backups

        self.plan.backup_retention_daily = 2
        self.plan.backup_retention_weekly = 1
        self.plan.save(update_fields=["backup_retention_daily", "backup_retention_weekly"])

        old_marked = self._make_backup()
        BackupRecord.objects.filter(id=old_marked.id).update(
            is_weekly_marker=True, created_at=datetime(2026, 1, 1, tzinfo=timezone.utc)
        )
        recent = [self._make_backup() for _ in range(3)]
        for i, backup in enumerate(recent):
            BackupRecord.objects.filter(id=backup.id).update(created_at=datetime(2026, 3, i + 1, tzinfo=timezone.utc))

        run_scheduled_backups()

        remaining = set(BackupRecord.objects.filter(environment=self.production, kind="scheduled").values_list("id", flat=True))
        # The 2 most recent (daily) plus the old weekly-marked one, which
        # would otherwise have been pruned by the daily-only rule.
        self.assertEqual(remaining, {old_marked.id, recent[-1].id, recent[-2].id})

    def test_new_scheduled_backup_is_marked_weekly_on_first_backup_of_the_iso_week(self):
        from environments.tasks import run_scheduled_backups

        self.plan.scheduled_backups_per_day = 1
        self.plan.save(update_fields=["scheduled_backups_per_day"])

        run_scheduled_backups()

        backup = BackupRecord.objects.get(environment=self.production, kind="scheduled")
        self.assertTrue(backup.is_weekly_marker)

        # A second backup later the same ISO week must NOT also be marked.
        BackupRecord.objects.filter(id=backup.id).update(created_at=datetime.now(timezone.utc) - timedelta(days=1))
        run_scheduled_backups()
        backups = BackupRecord.objects.filter(environment=self.production, kind="scheduled").order_by("created_at")
        self.assertEqual(list(backups.values_list("is_weekly_marker", flat=True)), [True, False])
