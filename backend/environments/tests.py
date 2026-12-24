from datetime import datetime, timedelta, timezone
from github_integration.client import GitHubIntegrationError
from unittest.mock import Mock, patch

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from billing.models import Plan
from deployment_engine.adapter import DeploymentHandle, DeploymentStillBuilding, EnvironmentStatus, ShellResult
from deployment_engine.database_backups import dump_database, restore_database
from deployment_engine.loki import LokiClient
from deployment_engine.prometheus import PrometheusClient
from github_integration.testing import connected
from environments.models import BackupRecord, Deployment, Domain, Environment
from infrastructure.models import DeploymentRegion, Server
from projects.models import Project
from workspaces.models import Workspace


class GoogleDriveBackupStorageTests(TestCase):
    """
    environments/backup_storage.py's GoogleDriveBackupStorage: previously
    selecting "google_drive" as the backup target raised a hardcoded
    "not built yet" error (BackupStorageError) regardless of credentials --
    now it's a real integration against a Google Cloud Console OAuth app's
    refresh_token, mirroring S3BackupStorage's shape (save/read/
    download_url/delete/save_platform).
    """

    def _storage(self):
        from environments.backup_storage import GoogleDriveBackupStorage

        return GoogleDriveBackupStorage(
            {"client_id": "cid", "client_secret": "csecret", "refresh_token": "rtoken", "folder_id": "folder123"}
        )

    def test_missing_credentials_raises_a_clear_error(self):
        from environments.backup_storage import BackupStorageError, GoogleDriveBackupStorage

        with self.assertRaises(BackupStorageError):
            GoogleDriveBackupStorage({})

    @patch("environments.backup_storage.requests.get")
    @patch("environments.backup_storage.requests.post")
    def test_save_creates_a_project_folder_and_uploads_into_it(self, mock_post, mock_get):
        # access_token, then folder-create (no existing folder found), then the file upload itself.
        mock_post.side_effect = [
            Mock(status_code=200, json=lambda: {"access_token": "atoken"}),
            Mock(status_code=200, json=lambda: {"id": "project-folder-1"}),
            Mock(status_code=200, json=lambda: {"id": "drive-file-1"}),
        ]
        mock_get.return_value = Mock(status_code=200, json=lambda: {"files": []})
        project = Mock(id="11111111-2222-3333-4444-555555555555")
        project.name = "Acme App"
        env = Mock(project=project, kind="production", branch="main")
        storage = self._storage()

        storage_key, size = storage.save(env, b"backup-bytes")

        self.assertEqual(storage_key, "drive-file-1")
        self.assertEqual(size, len(b"backup-bytes"))

        folder_lookup = mock_get.call_args
        self.assertIn("Acme App-11111111", folder_lookup.kwargs["params"]["q"])
        self.assertIn("folder123", folder_lookup.kwargs["params"]["q"])

        folder_create = mock_post.call_args_list[1]
        self.assertEqual(folder_create.kwargs["json"]["parents"], ["folder123"])

        upload_call = mock_post.call_args_list[2]
        self.assertEqual(upload_call.kwargs["params"]["uploadType"], "multipart")
        self.assertIn(b"backup-bytes", upload_call.kwargs["data"])
        self.assertIn(b"production-main-", upload_call.kwargs["data"])

    @patch("environments.backup_storage.requests.get")
    @patch("environments.backup_storage.requests.post")
    def test_save_reuses_an_existing_project_folder_instead_of_creating_a_duplicate(self, mock_post, mock_get):
        mock_post.side_effect = [
            Mock(status_code=200, json=lambda: {"access_token": "atoken"}),
            Mock(status_code=200, json=lambda: {"id": "drive-file-1"}),
        ]
        mock_get.return_value = Mock(status_code=200, json=lambda: {"files": [{"id": "existing-folder"}]})
        project = Mock(id="11111111-2222-3333-4444-555555555555")
        project.name = "Acme App"
        env = Mock(project=project, kind="production", branch="main")
        storage = self._storage()

        storage.save(env, b"backup-bytes")

        # Only 2 POSTs: token refresh + the upload itself -- no folder-create call.
        self.assertEqual(mock_post.call_count, 2)
        upload_call = mock_post.call_args_list[1]
        self.assertEqual(upload_call.kwargs["params"]["uploadType"], "multipart")

    @patch("environments.backup_storage.requests.get")
    @patch("environments.backup_storage.requests.post")
    def test_two_backups_for_the_same_project_reuse_the_cached_folder_lookup(self, mock_post, mock_get):
        mock_post.side_effect = [
            Mock(status_code=200, json=lambda: {"access_token": "atoken"}),
            Mock(status_code=200, json=lambda: {"id": "drive-file-1"}),
            Mock(status_code=200, json=lambda: {"id": "drive-file-2"}),
        ]
        mock_get.return_value = Mock(status_code=200, json=lambda: {"files": [{"id": "existing-folder"}]})
        project = Mock(id="11111111-2222-3333-4444-555555555555")
        project.name = "Acme App"
        env = Mock(project=project, kind="production", branch="main")
        storage = self._storage()

        storage.save(env, b"first")
        storage.save(env, b"second")

        # Folder lookup (GET) happens once, not once per backup.
        self.assertEqual(mock_get.call_count, 1)

    @patch("environments.backup_storage.requests.get")
    @patch("environments.backup_storage.requests.post")
    def test_read_downloads_via_alt_media(self, mock_post, mock_get):
        mock_post.return_value = Mock(status_code=200, json=lambda: {"access_token": "atoken"})
        mock_get.return_value = Mock(status_code=200, content=b"the-bytes")
        storage = self._storage()

        data = storage.read("drive-file-1")

        self.assertEqual(data, b"the-bytes")
        self.assertEqual(mock_get.call_args.kwargs["params"], {"alt": "media"})

    @patch("environments.backup_storage.requests.get")
    @patch("environments.backup_storage.requests.post")
    def test_read_raises_on_missing_file(self, mock_post, mock_get):
        from environments.backup_storage import BackupStorageError

        mock_post.return_value = Mock(status_code=200, json=lambda: {"access_token": "atoken"})
        mock_get.return_value = Mock(status_code=404, text="not found")
        storage = self._storage()

        with self.assertRaises(BackupStorageError):
            storage.read("gone")

    def test_download_url_is_none_no_presigned_concept(self):
        self.assertIsNone(self._storage().download_url("drive-file-1"))

    @patch("environments.backup_storage.requests.delete")
    @patch("environments.backup_storage.requests.post")
    def test_delete_calls_the_drive_api(self, mock_post, mock_delete):
        mock_post.return_value = Mock(status_code=200, json=lambda: {"access_token": "atoken"})
        mock_delete.return_value = Mock(status_code=200)
        self._storage().delete("drive-file-1")

        mock_delete.assert_called_once()
        self.assertIn("drive-file-1", mock_delete.call_args.args[0])

    @patch("environments.backup_storage.requests.get")
    @patch("environments.backup_storage.requests.post")
    def test_save_platform_uses_a_dedicated_folder_not_a_project_folder(self, mock_post, mock_get):
        mock_post.side_effect = [
            Mock(status_code=200, json=lambda: {"access_token": "atoken"}),
            Mock(status_code=200, json=lambda: {"id": "platform-folder"}),
            Mock(status_code=200, json=lambda: {"id": "drive-file-1"}),
        ]
        mock_get.return_value = Mock(status_code=200, json=lambda: {"files": []})
        storage = self._storage()

        storage.save_platform(b"platform-db")

        folder_lookup = mock_get.call_args
        self.assertIn("platform-backups", folder_lookup.kwargs["params"]["q"])


class BackupTargetSelectionTests(TestCase):
    def test_google_drive_target_no_longer_hardcoded_unavailable(self):
        from environments.backup_storage import BackupStorageError, get_backup_storage

        platform = Mock(backup_target="google_drive", main_backup_storage_id=None)
        # Real credentials aren't configured in this test -- the error
        # must now be about missing credentials, not "isn't built yet".
        with self.assertRaises(BackupStorageError) as ctx:
            get_backup_storage(platform)
        self.assertIn("missing credential", str(ctx.exception))
        self.assertNotIn("isn't built yet", str(ctx.exception))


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


class DedicatedServerMigrationTests(_ProjectFixtureTestCase):
    """
    environments/dedicated_migration_tasks.py: a plan upgrade requiring a
    dedicated server used to change nothing about where the project's
    environments actually ran -- placement only ever ran at first deploy.
    Mirrors odoo_tasks.py's proven backup -> risky op -> health check ->
    rollback shape: engine is fully mocked so every branch (success, each
    failure point, the DeploymentStillBuilding resume) is exercised
    directly without needing real infrastructure.
    """

    def setUp(self):
        super().setUp()
        self.dedicated_server = Server.objects.create(
            name="dedicated-1", provider="other", region="local", hostname_or_ip="127.0.0.4",
            total_cpu=8, total_ram_mb=16384, total_disk_gb=200, deployment_engine_ref="dedicated-1",
            is_dedicated=True, dedicated_to_workspace=self.workspace,
        )
        self.original_server_id = self.production.server_id

    def _mock_engine(self, **overrides):
        engine = Mock()
        engine.dump_data.return_value = b"real-dump-bytes"
        engine.deploy.return_value = DeploymentHandle(image_ref="img-1", container_ref="container-new")
        engine.inspect.return_value = EnvironmentStatus(running=True, healthy=True, container_ref="container-new")
        for key, value in overrides.items():
            setattr(engine, key, value)
        return engine

    def test_never_deployed_environment_just_repoints_server(self):
        from environments.dedicated_migration_tasks import migrate_environment_to_dedicated_server

        # This project's fixture deploy used the fake engine at setup time
        # and never created a real Deployment(status="succeeded") row here
        # since we're about to mock the engine fresh -- simulate "never
        # deployed" explicitly regardless of fixture history.
        Deployment.objects.filter(environment=self.production).delete()

        with patch("environments.dedicated_migration_tasks.get_engine") as mock_get_engine:
            engine = self._mock_engine()
            mock_get_engine.return_value = engine
            migrate_environment_to_dedicated_server(self.production.id, self.dedicated_server.id)

        self.production.refresh_from_db()
        self.assertEqual(self.production.server_id, self.dedicated_server.id)
        # Nothing was ever deployed, so nothing about the environment's own
        # status changes here -- only which server its *next* deploy lands on.
        engine.dump_data.assert_not_called()
        engine.deploy.assert_not_called()
        self.assertFalse(BackupRecord.objects.filter(environment=self.production).exists())

    def _seed_successful_deployment(self):
        Deployment.objects.create(environment=self.production, git_commit_sha="a" * 40, status="succeeded", triggered_by="manual")

    def test_successful_migration_moves_data_and_marks_running(self):
        from environments.dedicated_migration_tasks import migrate_environment_to_dedicated_server
        from notifications.models import Notification

        self._seed_successful_deployment()

        with patch("environments.dedicated_migration_tasks.get_engine") as mock_get_engine:
            engine = self._mock_engine()
            mock_get_engine.return_value = engine
            migrate_environment_to_dedicated_server(self.production.id, self.dedicated_server.id)

        self.production.refresh_from_db()
        self.assertEqual(self.production.server_id, self.dedicated_server.id)
        self.assertEqual(self.production.status, "running")
        self.assertEqual(self.production.container_ref, "container-new")

        engine.dump_data.assert_called_once()
        engine.delete.assert_called_once()
        engine.deploy.assert_called_once_with(self.production, "a" * 40)
        engine.restore_data.assert_called_once_with(self.production, b"real-dump-bytes")

        self.assertTrue(BackupRecord.objects.filter(environment=self.production, kind="pre_migration").exists())
        migration_deployment = Deployment.objects.filter(environment=self.production, triggered_by="migration").first()
        self.assertIsNotNone(migration_deployment)
        self.assertEqual(migration_deployment.status, "succeeded")
        self.assertTrue(Notification.objects.filter(project=self.project, kind="environment_migrated").exists())

    def test_backup_failure_leaves_environment_untouched_on_original_server(self):
        from environments.backup_storage import BackupStorageError
        from environments.dedicated_migration_tasks import migrate_environment_to_dedicated_server

        self._seed_successful_deployment()

        with patch("environments.dedicated_migration_tasks.get_engine") as mock_get_engine:
            engine = self._mock_engine()
            engine.dump_data.side_effect = BackupStorageError("disk full")
            mock_get_engine.return_value = engine
            migrate_environment_to_dedicated_server(self.production.id, self.dedicated_server.id)

        self.production.refresh_from_db()
        self.assertEqual(self.production.server_id, self.original_server_id)
        self.assertEqual(self.production.status, "running")
        engine.delete.assert_not_called()

    def test_teardown_failure_leaves_environment_untouched_on_original_server(self):
        from environments.dedicated_migration_tasks import migrate_environment_to_dedicated_server

        self._seed_successful_deployment()

        with patch("environments.dedicated_migration_tasks.get_engine") as mock_get_engine:
            engine = self._mock_engine()
            engine.delete.side_effect = RuntimeError("Coolify API 500")
            mock_get_engine.return_value = engine
            migrate_environment_to_dedicated_server(self.production.id, self.dedicated_server.id)

        self.production.refresh_from_db()
        self.assertEqual(self.production.server_id, self.original_server_id)
        self.assertEqual(self.production.status, "running")
        engine.deploy.assert_not_called()

    def test_new_server_deploy_failure_rolls_back_to_original_server(self):
        from environments.dedicated_migration_tasks import migrate_environment_to_dedicated_server

        self._seed_successful_deployment()

        with patch("environments.dedicated_migration_tasks.get_engine") as mock_get_engine:
            engine = self._mock_engine()
            # First call: the new-server deploy, which fails. Second call:
            # _rollback_to_original_server's own deploy attempt, which succeeds.
            engine.deploy.side_effect = [RuntimeError("build failed"), DeploymentHandle(image_ref="img-old", container_ref="container-old")]
            mock_get_engine.return_value = engine
            migrate_environment_to_dedicated_server(self.production.id, self.dedicated_server.id)

        self.production.refresh_from_db()
        # Rolled back -- ends up back on the original server, running again.
        self.assertEqual(self.production.server_id, self.original_server_id)
        self.assertEqual(self.production.status, "running")
        engine.restore_data.assert_not_called()
        self.assertTrue(
            [r for r in Deployment.objects.filter(environment=self.production, triggered_by="migration")][0].status
            == "failed"
        )

    def test_restore_failure_rolls_back_to_original_server(self):
        from environments.dedicated_migration_tasks import migrate_environment_to_dedicated_server

        self._seed_successful_deployment()

        with patch("environments.dedicated_migration_tasks.get_engine") as mock_get_engine:
            engine = self._mock_engine()
            engine.restore_data.side_effect = RuntimeError("restore failed")
            mock_get_engine.return_value = engine
            migrate_environment_to_dedicated_server(self.production.id, self.dedicated_server.id)

        self.production.refresh_from_db()
        self.assertEqual(self.production.server_id, self.original_server_id)
        self.assertEqual(self.production.status, "running")

    def test_health_check_failure_rolls_back_to_original_server(self):
        from environments.dedicated_migration_tasks import migrate_environment_to_dedicated_server

        self._seed_successful_deployment()

        with patch("environments.dedicated_migration_tasks.get_engine") as mock_get_engine:
            engine = self._mock_engine(inspect=Mock(return_value=EnvironmentStatus(running=False, healthy=False, container_ref="", detail="never came up")))
            mock_get_engine.return_value = engine
            with patch("environments.dedicated_migration_tasks.time.sleep"):
                migrate_environment_to_dedicated_server(self.production.id, self.dedicated_server.id)

        self.production.refresh_from_db()
        self.assertEqual(self.production.server_id, self.original_server_id)
        self.assertEqual(self.production.status, "running")

    def test_still_building_resumes_without_re_deploying(self):
        from environments.dedicated_migration_tasks import (
            migrate_environment_to_dedicated_server,
            resume_dedicated_migration_deploy_wait,
        )

        self._seed_successful_deployment()

        with patch("environments.dedicated_migration_tasks.get_engine") as mock_get_engine:
            engine = self._mock_engine()
            engine.deploy.side_effect = DeploymentStillBuilding("still building", resume_token="dep-uuid-1")
            mock_get_engine.return_value = engine
            with patch(
                "environments.dedicated_migration_tasks.resume_dedicated_migration_deploy_wait.apply_async"
            ) as mock_apply_async:
                migrate_environment_to_dedicated_server(self.production.id, self.dedicated_server.id)

        self.production.refresh_from_db()
        # Already moved to the new server and mid-build -- not rolled back,
        # since a slow build isn't a failure.
        self.assertEqual(self.production.server_id, self.dedicated_server.id)
        self.assertEqual(self.production.status, "migrating")
        mock_apply_async.assert_called_once()

        migration_deployment = Deployment.objects.get(environment=self.production, triggered_by="migration")

        with patch("environments.dedicated_migration_tasks.get_engine") as mock_get_engine:
            engine = self._mock_engine()
            engine.wait_for_deploy.return_value = DeploymentHandle(image_ref="img-1", container_ref="container-new")
            mock_get_engine.return_value = engine
            resume_dedicated_migration_deploy_wait(
                self.production.id, migration_deployment.id, self.original_server_id, "dep-uuid-1"
            )

        self.production.refresh_from_db()
        self.assertEqual(self.production.status, "running")
        self.assertEqual(self.production.server_id, self.dedicated_server.id)
        engine.deploy.assert_not_called()
        engine.wait_for_deploy.assert_called_once_with(self.production, "dep-uuid-1")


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
        connected(self.owner, "real-install-1", "acme")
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


class OdooDeploymentStillBuildingResumeTests(OdooDockerfileCommitTests):
    """
    Same DeploymentStillBuilding handling as environments/tasks.py's
    run_deployment (see DeploymentStillBuildingResumeTests below), but for
    the Odoo pipeline -- which auto-rolls-back to the last known-good
    deployment on *any* reported failure. Misreporting a merely-slow build
    as failed here doesn't just mislabel a status, it triggers a real
    rollback deploy against a build that may have still been about to
    succeed (the exact live-Odoo scenario this session hit).
    """

    def test_still_building_marks_deploying_not_failed_and_does_not_roll_back(self):
        from environments.odoo_tasks import run_odoo_deployment

        deployment = Deployment.objects.create(environment=self.production, git_commit_sha="a" * 40, triggered_by="manual")

        with patch("environments.odoo_tasks.ensure_dockerfile") as mock_ensure, \
             patch("environments.odoo_tasks.get_engine") as mock_get_engine, \
             patch("environments.odoo_tasks.resume_odoo_deployment_wait") as mock_resume, \
             patch("environments.odoo_tasks._attempt_rollback") as mock_rollback:
            mock_ensure.return_value = None  # short-circuit: pretend it already exists
            mock_get_engine.return_value.deploy.side_effect = DeploymentStillBuilding("still building", resume_token="dep-uuid-1")
            run_odoo_deployment(deployment.id)

        deployment.refresh_from_db()
        self.assertEqual(deployment.status, "deploying")
        self.assertEqual(deployment.image_ref, "dep-uuid-1")
        mock_resume.apply_async.assert_called_once_with(args=[deployment.id], countdown=30)
        mock_rollback.assert_not_called()


class _OdooProjectFixtureTestCase(TestCase):
    """
    Real project (one production environment) on an Odoo-stack plan, with
    a manual GitHub installation so run_odoo_deployment's Dockerfile-
    commit step (github_integration.client.ensure_dockerfile, exercised
    separately by OdooDockerfileCommitTests) is skipped and no network
    calls are needed -- these tests are about the rest of the pipeline
    (backup, module update, health check, rollback), not that step.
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
        res = self.client.post(
            "/api/projects/",
            {
                "name": "Odoo App", "stack": "odoo", "stack_version": "18", "database": "postgres",
                "plan_id": str(self.plan.id), "billing_period": "monthly", "start_trial": True,
                "installation_id": "manual-test", "repo_full_name": "acme/odoo-addons", "default_branch": "main",
                "staging_branches": [], "repo_source": "imported",
                "runtime_config": {"app_port": 8069, "health_check_path": "/web/login"},
            },
            format="json",
        )
        assert res.status_code == 201, res.data
        self.project = Project.objects.get(id=res.data["id"])
        self.production = self.project.environments.get(kind="production")


class OdooDeploymentPipelineTests(_OdooProjectFixtureTestCase):
    """
    Baseline coverage for docs/dev/06-odoo-pipeline.md's real sequence
    (backup -> build/deploy -> maintenance window -> targeted module
    update -> health check -> success, or automatic rollback) -- live-
    tested many times this session but, before this, asserted by exactly
    zero tests (OdooDockerfileCommitTests only covers the Dockerfile-
    commit step).
    """

    def test_first_deploy_skips_pre_migration_backup_and_succeeds(self):
        from environments.odoo_tasks import run_odoo_deployment

        deployment = Deployment.objects.create(environment=self.production, git_commit_sha="a" * 40, triggered_by="manual")

        with patch("environments.odoo_tasks.get_engine") as mock_get_engine:
            engine = mock_get_engine.return_value
            engine.deploy.return_value = DeploymentHandle(image_ref="img-1", container_ref="app-1")
            engine.inspect.return_value = EnvironmentStatus(running=True, healthy=True, container_ref="app-1")
            run_odoo_deployment(deployment.id)

        engine.dump_data.assert_not_called()  # no real Odoo data yet worth protecting
        engine.set_maintenance_mode.assert_any_call(self.production, True)
        engine.set_maintenance_mode.assert_any_call(self.production, False)
        deployment.refresh_from_db()
        self.production.refresh_from_db()
        self.assertEqual(deployment.status, "succeeded")
        self.assertEqual(self.production.status, "running")
        self.assertFalse(self.production.maintenance_mode)

    def test_second_deploy_takes_a_pre_migration_backup(self):
        from environments.odoo_tasks import run_odoo_deployment

        Deployment.objects.create(environment=self.production, git_commit_sha="a" * 40, triggered_by="manual", status="succeeded")
        deployment = Deployment.objects.create(environment=self.production, git_commit_sha="b" * 40, triggered_by="manual")

        with patch("environments.odoo_tasks.get_engine") as mock_get_engine, \
             patch("environments.odoo_tasks.get_backup_storage") as mock_get_storage:
            engine = mock_get_engine.return_value
            engine.dump_data.return_value = b"dump-bytes"
            engine.deploy.return_value = DeploymentHandle(image_ref="img-2", container_ref="app-1")
            engine.inspect.return_value = EnvironmentStatus(running=True, healthy=True, container_ref="app-1")
            mock_get_storage.return_value.save.return_value = ("key-1", 100)
            run_odoo_deployment(deployment.id)

        engine.dump_data.assert_called_once_with(self.production)
        self.assertTrue(BackupRecord.objects.filter(environment=self.production, kind="pre_migration").exists())
        deployment.refresh_from_db()
        self.assertEqual(deployment.status, "succeeded")

    def test_module_update_failure_fails_and_rolls_back_to_last_success(self):
        from environments.odoo_tasks import run_odoo_deployment

        previous = Deployment.objects.create(environment=self.production, git_commit_sha="a" * 40, triggered_by="manual", status="succeeded")
        deployment = Deployment.objects.create(
            environment=self.production, git_commit_sha="b" * 40, triggered_by="manual", odoo_modules=["sale"],
        )

        with patch("environments.odoo_tasks.get_engine") as mock_get_engine, \
             patch("environments.odoo_tasks.get_backup_storage") as mock_get_storage:
            engine = mock_get_engine.return_value
            engine.dump_data.return_value = b"dump-bytes"
            mock_get_storage.return_value.save.return_value = ("key-1", 100)
            engine.deploy.return_value = DeploymentHandle(image_ref="img-2", container_ref="app-1")
            engine.update_modules.return_value = ShellResult(output="ModuleNotFoundError", exit_code=1)
            run_odoo_deployment(deployment.id)

        deployment.refresh_from_db()
        self.assertEqual(deployment.status, "failed")
        self.production.refresh_from_db()
        self.assertFalse(self.production.maintenance_mode)  # always left, even on failure
        rollback = Deployment.objects.filter(environment=self.production, triggered_by="rollback").first()
        self.assertIsNotNone(rollback)
        self.assertEqual(rollback.git_commit_sha, previous.git_commit_sha)
        self.assertEqual(rollback.status, "rolled_back")

    def test_health_check_failure_fails_and_rolls_back(self):
        from environments.odoo_tasks import run_odoo_deployment

        previous = Deployment.objects.create(environment=self.production, git_commit_sha="a" * 40, triggered_by="manual", status="succeeded")
        deployment = Deployment.objects.create(environment=self.production, git_commit_sha="b" * 40, triggered_by="manual")

        with patch("environments.odoo_tasks.get_engine") as mock_get_engine, \
             patch("environments.odoo_tasks.get_backup_storage") as mock_get_storage, \
             patch("environments.odoo_tasks.time.sleep"):
            engine = mock_get_engine.return_value
            engine.dump_data.return_value = b"dump-bytes"
            mock_get_storage.return_value.save.return_value = ("key-1", 100)
            # First deploy() call is the failing deploy; the rollback's own
            # engine.deploy() call (inside _attempt_rollback) succeeds.
            engine.deploy.return_value = DeploymentHandle(image_ref="img-2", container_ref="app-1")
            engine.inspect.return_value = EnvironmentStatus(running=True, healthy=False, container_ref="app-1", detail="unhealthy")
            run_odoo_deployment(deployment.id)

        deployment.refresh_from_db()
        self.assertEqual(deployment.status, "failed")
        rollback = Deployment.objects.filter(environment=self.production, triggered_by="rollback").first()
        self.assertIsNotNone(rollback)
        self.assertEqual(rollback.git_commit_sha, previous.git_commit_sha)

    def test_first_deploy_failure_has_no_rollback_target(self):
        from environments.odoo_tasks import run_odoo_deployment

        deployment = Deployment.objects.create(environment=self.production, git_commit_sha="a" * 40, triggered_by="manual")

        with patch("environments.odoo_tasks.get_engine") as mock_get_engine:
            mock_get_engine.return_value.deploy.side_effect = RuntimeError("build exploded")
            run_odoo_deployment(deployment.id)

        deployment.refresh_from_db()
        self.assertEqual(deployment.status, "failed")
        self.assertFalse(Deployment.objects.filter(environment=self.production, triggered_by="rollback").exists())


class DeploymentStillBuildingResumeTests(_ProjectFixtureTestCase):
    """
    deployment_engine/coolify_engine.py's _wait_for_deployment used to
    raise a plain CoolifyAPIError when its own ~900s wait window elapsed
    with the build still in progress -- run_deployment treated that
    identically to a real build failure, reporting a possibly-still-
    succeeding slow build (large image pull, cold build cache) as
    "failed" (hit for real once against a live build this session).
    DeploymentStillBuilding now carries a resume_token so the same build
    can be checked again instead of being reported failed outright.
    """

    def test_still_building_marks_deploying_not_failed_and_schedules_resume(self):
        from environments.tasks import run_deployment

        deployment = Deployment.objects.create(environment=self.production, git_commit_sha="a" * 40, triggered_by="manual")
        with patch("environments.tasks.get_engine") as mock_get_engine, \
             patch("environments.tasks.resume_deployment_wait") as mock_resume:
            mock_get_engine.return_value.deploy.side_effect = DeploymentStillBuilding("still building", resume_token="dep-uuid-1")
            run_deployment(deployment.id)

        deployment.refresh_from_db()
        self.assertEqual(deployment.status, "deploying")
        self.assertEqual(deployment.image_ref, "dep-uuid-1")
        mock_resume.apply_async.assert_called_once_with(args=[deployment.id], countdown=30)

    def test_resume_succeeds_once_build_finishes(self):
        from environments.tasks import resume_deployment_wait

        deployment = Deployment.objects.create(
            environment=self.production, git_commit_sha="a" * 40, triggered_by="manual",
            status="deploying", image_ref="dep-uuid-1",
        )
        with patch("environments.tasks.get_engine") as mock_get_engine:
            mock_get_engine.return_value.wait_for_deploy.return_value = DeploymentHandle(image_ref="dep-uuid-1", container_ref="app-1")
            mock_get_engine.return_value.inspect.return_value = EnvironmentStatus(running=True, healthy=True, container_ref="app-1")
            resume_deployment_wait(deployment.id)

        deployment.refresh_from_db()
        self.production.refresh_from_db()
        self.assertEqual(deployment.status, "succeeded")
        self.assertEqual(self.production.status, "running")
        self.assertEqual(self.production.container_ref, "app-1")

    def test_resume_gives_up_and_fails_after_max_extensions(self):
        from environments.tasks import resume_deployment_wait

        deployment = Deployment.objects.create(
            environment=self.production, git_commit_sha="a" * 40, triggered_by="manual",
            status="deploying", image_ref="dep-uuid-1",
        )
        with patch("environments.tasks.get_engine") as mock_get_engine, \
             patch("environments.tasks.resume_deployment_wait.apply_async") as mock_apply_async:
            mock_get_engine.return_value.wait_for_deploy.side_effect = DeploymentStillBuilding("still building", resume_token="dep-uuid-1")
            resume_deployment_wait(deployment.id, attempt=3)

        deployment.refresh_from_db()
        self.assertEqual(deployment.status, "failed")
        mock_apply_async.assert_not_called()


class SupersededDeploymentCancellationTests(_ProjectFixtureTestCase):
    """
    environments/tasks.py's _is_superseded(): rapid successive pushes
    each queued their own real, full build strictly behind the last
    (environment_deploy_lock correctly prevented them running
    concurrently) -- but nothing stopped every single one from still
    running in turn, even though only the final push's result would ever
    matter. A queued-but-not-yet-building deployment is now cancelled
    outright the moment a newer one for the same environment exists;
    a build already past that point always finishes uninterrupted.
    """

    def test_older_queued_deployment_is_cancelled_when_a_newer_one_exists(self):
        from environments.tasks import run_deployment

        older = Deployment.objects.create(environment=self.production, git_commit_sha="a" * 40, triggered_by="push")
        Deployment.objects.create(environment=self.production, git_commit_sha="b" * 40, triggered_by="push")

        with patch("environments.tasks.get_engine") as mock_get_engine:
            run_deployment(older.id)

        older.refresh_from_db()
        self.assertEqual(older.status, "cancelled")
        mock_get_engine.return_value.deploy.assert_not_called()

    def test_the_newest_deployment_still_builds_normally(self):
        from environments.tasks import run_deployment

        Deployment.objects.create(environment=self.production, git_commit_sha="a" * 40, triggered_by="push")
        newest = Deployment.objects.create(environment=self.production, git_commit_sha="b" * 40, triggered_by="push")

        with patch("environments.tasks.get_engine") as mock_get_engine:
            mock_get_engine.return_value.deploy.return_value = DeploymentHandle(image_ref="img-1", container_ref="app-1")
            mock_get_engine.return_value.inspect.return_value = EnvironmentStatus(running=True, healthy=True, container_ref="app-1")
            run_deployment(newest.id)

        newest.refresh_from_db()
        self.assertEqual(newest.status, "succeeded")
        mock_get_engine.return_value.deploy.assert_called_once_with(self.production, "b" * 40)

    def test_a_deployment_with_no_newer_sibling_is_unaffected(self):
        from environments.tasks import run_deployment

        deployment = Deployment.objects.create(environment=self.production, git_commit_sha="a" * 40, triggered_by="push")

        with patch("environments.tasks.get_engine") as mock_get_engine:
            mock_get_engine.return_value.deploy.return_value = DeploymentHandle(image_ref="img-1", container_ref="app-1")
            mock_get_engine.return_value.inspect.return_value = EnvironmentStatus(running=True, healthy=True, container_ref="app-1")
            run_deployment(deployment.id)

        deployment.refresh_from_db()
        self.assertEqual(deployment.status, "succeeded")

    def test_a_newer_deployment_on_a_different_environment_does_not_cancel_this_one(self):
        from environments.tasks import run_deployment

        deployment = Deployment.objects.create(environment=self.production, git_commit_sha="a" * 40, triggered_by="push")
        Deployment.objects.create(environment=self.staging, git_commit_sha="b" * 40, triggered_by="push")

        with patch("environments.tasks.get_engine") as mock_get_engine:
            mock_get_engine.return_value.deploy.return_value = DeploymentHandle(image_ref="img-1", container_ref="app-1")
            mock_get_engine.return_value.inspect.return_value = EnvironmentStatus(running=True, healthy=True, container_ref="app-1")
            run_deployment(deployment.id)

        deployment.refresh_from_db()
        self.assertEqual(deployment.status, "succeeded")

    def test_cancellation_is_recorded_in_the_audit_trail(self):
        from audit.models import AuditEvent
        from environments.tasks import run_deployment

        older = Deployment.objects.create(environment=self.production, git_commit_sha="a" * 40, triggered_by="push")
        Deployment.objects.create(environment=self.production, git_commit_sha="b" * 40, triggered_by="push")

        with patch("environments.tasks.get_engine"):
            run_deployment(older.id)

        self.assertTrue(AuditEvent.objects.filter(action="deployment.cancelled", target_id=older.id).exists())


class OdooSupersededDeploymentCancellationTests(_OdooProjectFixtureTestCase):
    def test_older_queued_odoo_deployment_is_cancelled_when_a_newer_one_exists(self):
        from environments.odoo_tasks import run_odoo_deployment

        older = Deployment.objects.create(environment=self.production, git_commit_sha="a" * 40, triggered_by="push")
        Deployment.objects.create(environment=self.production, git_commit_sha="b" * 40, triggered_by="push")

        with patch("environments.odoo_tasks.get_engine") as mock_get_engine:
            run_odoo_deployment(older.id)

        older.refresh_from_db()
        self.assertEqual(older.status, "cancelled")
        mock_get_engine.return_value.deploy.assert_not_called()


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


class ExtraStagingImmediateChargeTests(_ProjectFixtureTestCase):
    """
    environments/views.py's ProjectStagingEnvironmentCreateView: extra
    staging environments (beyond Plan.included_staging_count) used to only
    ever get billed by billing/tasks.py's nightly overage job -- letting a
    customer add one, use it, and delete it again before ever actually
    being charged (the same abuse loophole billing/views.py's
    SubscriptionAddOnView already closed for extra RAM/storage). Extra
    staging now gets a real, immediate charge too, gated by a real
    per-plan ceiling (Plan.max_extra_staging_count), the same shape as the
    RAM/storage add-ons. self.staging (from _ProjectFixtureTestCase) is
    already the plan's one included staging environment, so every branch
    added here is itself "extra".
    """

    def setUp(self):
        super().setUp()
        from billing.models import PricingRule

        PricingRule.objects.create(resource_type="staging_environment", stack="", unit_price_monthly_cents=500, unit_price_annual_cents=5000)
        self.plan.max_extra_staging_count = 2
        self.plan.save(update_fields=["max_extra_staging_count"])
        self.subscription = self.project.subscription
        self.subscription.status = "active"
        self.subscription.provider_subscription_id = "sub_live_staging"
        self.subscription.save(update_fields=["status", "provider_subscription_id"])

    def test_extra_staging_is_charged_immediately_when_live_billed(self):
        with patch("billing.providers.registry.get_provider") as mock_get_provider:
            res = self.client.post(
                f"/api/projects/{self.project.id}/environments/staging/",
                {"branch": "staging-2"},
                format="json",
            )

        self.assertEqual(res.status_code, 201, res.data)
        mock_get_provider.return_value.charge_addon_now.assert_called_once()
        self.assertEqual(mock_get_provider.return_value.charge_addon_now.call_args.kwargs["amount_cents"], 500)
        self.subscription.refresh_from_db()
        self.assertIsNotNone(self.subscription.extra_usage_billed_through)

    def test_a_failed_charge_blocks_the_environment_from_being_created(self):
        with patch("billing.providers.registry.get_provider") as mock_get_provider:
            mock_get_provider.return_value.charge_addon_now.side_effect = RuntimeError("card declined")
            res = self.client.post(
                f"/api/projects/{self.project.id}/environments/staging/",
                {"branch": "staging-2"},
                format="json",
            )

        self.assertEqual(res.status_code, 402)
        self.assertEqual(res.json()["error"]["code"], "payment_failed")
        self.assertFalse(Environment.objects.filter(project=self.project, branch="staging-2").exists())

    def test_extra_staging_is_free_during_trial(self):
        self.subscription.status = "trialing"
        self.subscription.provider_subscription_id = ""
        self.subscription.save(update_fields=["status", "provider_subscription_id"])

        with patch("billing.providers.registry.get_provider") as mock_get_provider:
            res = self.client.post(
                f"/api/projects/{self.project.id}/environments/staging/",
                {"branch": "staging-2"},
                format="json",
            )

        self.assertEqual(res.status_code, 201, res.data)
        mock_get_provider.assert_not_called()

    def test_exceeding_the_plan_ceiling_is_blocked(self):
        # plan.max_extra_staging_count == 2 (from setUp) -- staging-2 and
        # staging-3 fit (self.staging is already the 1 included one),
        # staging-4 doesn't.
        with patch("billing.providers.registry.get_provider"):
            for branch in ["staging-2", "staging-3"]:
                res = self.client.post(
                    f"/api/projects/{self.project.id}/environments/staging/",
                    {"branch": branch},
                    format="json",
                )
                assert res.status_code == 201, res.data

            res = self.client.post(
                f"/api/projects/{self.project.id}/environments/staging/",
                {"branch": "staging-4"},
                format="json",
            )

        self.assertEqual(res.status_code, 409)
        self.assertEqual(res.json()["error"]["code"], "staging_quota_exceeded")


class StagingScrubSqlTests(_ProjectFixtureTestCase):
    """
    deployment_engine/coolify_engine.py's CoolifyEngine.neutralize(): for
    every non-Odoo stack, Runcify has no generic way to scrub an arbitrary
    customer schema automatically, so a staging refresh copied a real
    production snapshot into staging/development with zero scrubbing.
    ProjectRuntimeConfig.staging_scrub_sql is an explicit customer opt-in:
    raw SQL run against staging's own database right after restore, never
    against production.
    """

    def test_configured_scrub_sql_runs_against_the_staging_database(self):
        from deployment_engine.coolify_engine import CoolifyEngine

        self.project.runtime_config.staging_scrub_sql = "UPDATE users SET email = 'redacted@example.com';"
        self.project.runtime_config.save(update_fields=["staging_scrub_sql"])
        self.staging.db_url = "postgres://user:pass@db:5432/staging_db"
        self.staging.save(update_fields=["db_url"])

        with patch("deployment_engine.coolify_engine.run_sql") as mock_run_sql:
            result = CoolifyEngine().neutralize(self.staging)

        mock_run_sql.assert_called_once_with(
            "postgres", "postgres://user:pass@db:5432/staging_db", "UPDATE users SET email = 'redacted@example.com';",
        )
        self.assertEqual(result.exit_code, 0)

    def test_no_scrub_sql_configured_does_nothing(self):
        from deployment_engine.coolify_engine import CoolifyEngine

        with patch("deployment_engine.coolify_engine.run_sql") as mock_run_sql:
            result = CoolifyEngine().neutralize(self.staging)

        mock_run_sql.assert_not_called()
        self.assertIsNone(result)

    def test_fake_engine_simulates_scrub_when_configured(self):
        from deployment_engine.fake_engine import FakeEngine

        self.project.runtime_config.staging_scrub_sql = "UPDATE users SET email = NULL;"
        self.project.runtime_config.save(update_fields=["staging_scrub_sql"])

        result = FakeEngine().neutralize(self.staging)

        self.assertEqual(result.exit_code, 0)
        self.assertIn("staging_scrub_sql", result.output)

    def test_fake_engine_does_nothing_when_not_configured(self):
        from deployment_engine.fake_engine import FakeEngine

        self.assertIsNone(FakeEngine().neutralize(self.staging))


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


class RestoreConcurrencyLockTests(_ProjectFixtureTestCase):
    """
    _execute_backup_restore() (shared by restore-to-staging and
    restore-to-production) was the only real deploy path in the codebase
    that never used environment_deploy_lock() -- every Celery-task-driven
    deploy (run_deployment, run_odoo_deployment, the dedicated-server
    migration tasks) already did. A live test sending two overlapping
    restore requests for the same environment hit a genuine Coolify-side
    conflict from both racing engine.deploy() at once; this is the
    regression test for the fix.
    """

    def setUp(self):
        super().setUp()
        res = self.client.post(f"/api/environments/{self.production.id}/backups/", "{}", content_type="application/json")
        assert res.status_code == 201, res.data
        self.backup_id = res.data["id"]

    def test_restore_to_staging_is_rejected_while_the_target_is_already_locked(self):
        from deployment_engine.locks import environment_deploy_lock

        with environment_deploy_lock(self.staging.id):
            res = self.client.post(
                f"/api/environments/backups/{self.backup_id}/restore-to-staging/",
                {"target_environment_id": str(self.staging.id)},
                format="json",
            )

        self.assertEqual(res.status_code, 409)
        self.assertEqual(res.json()["error"]["code"], "environment_locked")
        # The other in-progress operation's status must not be stomped on.
        self.staging.refresh_from_db()
        self.assertNotEqual(self.staging.status, "failed")

    def test_restore_to_staging_succeeds_once_unlocked(self):
        res = self.client.post(
            f"/api/environments/backups/{self.backup_id}/restore-to-staging/",
            {"target_environment_id": str(self.staging.id)},
            format="json",
        )

        self.assertEqual(res.status_code, 200, res.data)
        self.assertTrue(res.json()["restored"])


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
        connected(self.owner, "12345", "acme")
        with patch("projects.serializers.create_branch_from_source"), patch("projects.serializers.add_deploy_key"), patch("projects.serializers.branch_head", side_effect=GitHubIntegrationError("no network in tests")):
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
        connected(self.owner, "12345", "acme")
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
        # Fixed dates (Wed -> Thu of one ISO week) so the result never
        # depends on which weekday the suite happens to run on.
        from unittest import mock

        wed = datetime(2026, 1, 7, 12, 0, tzinfo=timezone.utc)
        BackupRecord.objects.filter(id=backup.id).update(created_at=wed)
        with mock.patch("django.utils.timezone.now", return_value=wed + timedelta(hours=25)):
            run_scheduled_backups()
        backups = BackupRecord.objects.filter(environment=self.production, kind="scheduled").order_by("created_at")
        self.assertEqual(list(backups.values_list("is_weekly_marker", flat=True)), [True, False])
