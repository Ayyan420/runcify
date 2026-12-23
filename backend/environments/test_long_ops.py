from unittest.mock import MagicMock, patch

from django.test import SimpleTestCase

from billing.tests import _ProjectFixtureTestCase
from deployment_engine.adapter import EnvironmentMetrics, LogLine, ShellResult
from deployment_engine.remote import WorkerEngine, engine_call, pack, unpack
from environments import long_ops
from environments.models import Domain, Environment
from notifications.models import Notification


class LongOperationTests(_ProjectFixtureTestCase):
    def setUp(self):
        super().setUp()
        self.staging = self.project.environments.get(kind="staging")
        self.production = self.project.environments.get(kind="production")
        Environment.objects.filter(pk=self.staging.pk).update(status="running")
        self.staging.refresh_from_db()

    def test_failure_marks_the_environment_failed_and_frees_the_lock(self):
        engine = MagicMock()
        engine.deploy.side_effect = RuntimeError("no space")
        with patch("environments.long_ops.get_engine", return_value=engine), self.assertRaisesRegex(RuntimeError, "no space"):
            long_ops.run("seed", self.staging, self.owner)
        self.staging.refresh_from_db()
        self.assertEqual((self.staging.status, self.staging.deploy_lock_acquired_at), ("failed", None))

    def test_a_copy_that_cannot_be_neutralised_is_stopped(self):
        for answer in (ShellResult(output="module missing", exit_code=1), RuntimeError("exec failed")):
            engine = MagicMock()
            engine.neutralize.side_effect = [answer]
            with self.assertRaisesRegex(RuntimeError, "stopped"):
                long_ops._neutralize_or_stop(engine, self.staging)
            engine.stop.assert_called_once_with(self.staging)

    def test_the_view_says_started_when_the_worker_needs_longer(self):
        with patch("environments.views.long_ops.run", side_effect=long_ops.StillWorking()):
            res = self.client.post(f"/api/environments/{self.staging.id}/backups/")
            self.assertEqual((res.status_code, res.json()["started"]), (202, True))
            res = self.client.post(f"/api/environments/{self.staging.id}/restart/")
            self.assertEqual((res.status_code, res.json()["started"]), (202, True))

    def test_the_project_is_told_only_when_nobody_waits_any_more(self):
        import time

        engine = MagicMock()
        engine.deploy.side_effect = RuntimeError("build broke")
        with patch("environments.long_ops.get_engine", return_value=engine):
            answer = long_ops.long_op("seed", str(self.staging.pk), None, {}, time.time())
            self.assertEqual((answer["kind"], answer["error"]), ("engine", "build broke"))
            self.assertEqual(Notification.objects.count(), 0)
            long_ops.long_op("seed", str(self.staging.pk), None, {}, time.time() - 60)
        self.assertIn("build broke", Notification.objects.get().message)

    def test_errors_come_back_as_the_same_kind(self):
        from deployment_engine.locks import EnvironmentLocked

        job = MagicMock()
        job.get.return_value = {"error": "busy", "kind": "locked"}
        with patch("environments.long_ops.runs_in_worker", return_value=True), patch("environments.long_ops.long_op.apply_async", return_value=job):
            with self.assertRaises(EnvironmentLocked):
                long_ops.run("seed", self.staging, self.owner)

    def test_nobody_can_claim_a_name_of_the_platform(self):
        url = f"/api/environments/{self.production.id}/domains/"
        with self.settings(FRONTEND_URL="https://console.host.example", ALLOWED_HOSTS=["testserver", ".host.example"]), patch("branding.domains.default_environment_domain", return_value="apps.host.example"), \
                patch("environments.dnscheck.check", return_value=(True, "ok")):
            for name in ("console.host.example", "CONSOLE.host.example", "host.example", "apps.host.example", "someone-else.apps.host.example"):
                self.assertEqual(self.client.post(url, {"hostname": name}, format="json").status_code, 400, name)
            res = self.client.post(url, {"hostname": "shop.customer.example"}, format="json")
        self.assertEqual((res.status_code, res.json()["dns_ok"]), (201, True))
        self.assertTrue(Domain.objects.filter(hostname="shop.customer.example", kind="custom").exists())


class WorkerEngineTests(_ProjectFixtureTestCase):
    def test_values_survive_the_trip(self):
        from datetime import datetime, timezone
        import json

        line = LogLine(timestamp=datetime(2026, 1, 2, tzinfo=timezone.utc), text="hi", level="info")
        self.assertEqual(unpack(json.loads(json.dumps(pack(line)))), line)
        metrics = EnvironmentMetrics(1.5, 2, 3, 0.0, 5, 0.0, 0.0, 0.0, 9, 0, 0)
        self.assertEqual(unpack(json.loads(json.dumps(pack(metrics)))), metrics)

    def test_calls_go_to_the_ops_queue_and_errors_are_raised(self):
        env = self.project.environments.first()
        job = MagicMock()
        job.get.return_value = {"error": "Docker is not running"}
        with patch("deployment_engine.remote.engine_call.apply_async", return_value=job) as send, self.assertRaisesRegex(RuntimeError, "not running"):
            WorkerEngine().stop(env)
        self.assertEqual(send.call_args.kwargs["queue"], "ops")

    def test_only_short_calls_are_accepted(self):
        env = self.project.environments.first()
        self.assertIn("not allowed", engine_call("deploy", str(env.pk), [])["error"])
        self.assertIn("not allowed", engine_call("__class__", str(env.pk), [])["error"])
        with self.assertRaises(AttributeError):
            WorkerEngine().deploy
        self.assertTrue(engine_call("get_metrics", str(env.pk), [])["result"])


class DatabaseToolTests(SimpleTestCase):
    def test_harmless_and_real_errors(self):
        from deployment_engine.db_tools import _errors

        self.assertEqual(_errors('psql:1: ERROR:  role "odoo" does not exist\nERROR:  unrecognized configuration parameter "transaction_timeout"\nNOTICE: x'), [])
        self.assertEqual(len(_errors('ERROR:  relation "a" already exists\nFATAL:  out of disk')), 2)

    def test_a_backup_of_another_database_type_is_refused(self):
        from deployment_engine.database_backups import DatabaseBackupError, _wrap
        from deployment_engine.db_tools import DatabaseTools

        run = MagicMock()
        with self.assertRaises(DatabaseBackupError):
            DatabaseTools("postgres", "db", run).restore(_wrap("mongodb", "mongodb-archive-gzip", b"x"))
        run.assert_not_called()

    def test_a_customer_file_is_never_read_by_this_machines_psql(self):
        from deployment_engine import database_backups as b

        with patch.object(b, "_resolve_docker_network", return_value=None), patch.object(b, "_run") as run, self.assertRaises(b.DatabaseBackupError):
            b.restore_database("postgres", "postgres://u:p@far/db", b"\\! touch /tmp/owned\n")
        run.assert_not_called()


class FailedDeployTests(_ProjectFixtureTestCase):
    def fail(self, env):
        from environments.models import Deployment
        from environments.tasks import run_deployment

        deployment = Deployment.objects.create(environment=env, git_commit_sha="b" * 40, triggered_by="manual")
        engine = MagicMock()
        engine.deploy.side_effect = RuntimeError("Build failed:\n" + "npm error line\n" * 300)
        with patch("environments.tasks.get_engine", return_value=engine):
            run_deployment(str(deployment.pk))
        deployment.refresh_from_db()
        env.refresh_from_db()
        return deployment

    def test_a_long_build_error_is_kept_and_a_first_deploy_says_failed(self):
        env = self.project.environments.get(kind="staging")
        env.deployments.all().delete()
        Environment.objects.filter(pk=env.pk).update(status="provisioning")
        env.refresh_from_db()
        deployment = self.fail(env)
        self.assertEqual((deployment.status, env.status), ("failed", "failed"))
        self.assertGreater(len(deployment.log_ref), 3000)
        self.assertTrue(Notification.objects.filter(project=self.project, kind="deployment_failed").exists())

    def test_a_later_failure_leaves_the_running_version_alone(self):
        from environments.models import Deployment

        env = self.project.environments.get(kind="staging")
        Deployment.objects.create(environment=env, git_commit_sha="a" * 40, triggered_by="manual", status="succeeded")
        Environment.objects.filter(pk=env.pk).update(status="running")
        env.refresh_from_db()
        self.fail(env)
        self.assertEqual(env.status, "running")


class BackupDownloadTests(_ProjectFixtureTestCase):
    def test_a_backup_kept_in_a_local_folder_downloads_readable(self):
        import io
        import tempfile
        import zipfile

        from branding.models import PlatformConfig
        from deployment_engine.database_backups import _wrap
        from environments.backup_storage import get_backup_storage
        from environments.models import BackupRecord

        platform = PlatformConfig.objects.first() or PlatformConfig()
        platform.backup_target, platform.backup_local_directory = "local_directory", tempfile.mkdtemp()
        platform.save()
        env = self.project.environments.get(kind="production")
        key, size = get_backup_storage(platform).save(env, _wrap("postgres", "plain-sql", b"SELECT 42;"))
        backup = BackupRecord.objects.create(environment=env, kind="manual", storage_key=key, size_bytes=size)
        res = self.client.get(f"/api/environments/backups/{backup.id}/download/")
        with zipfile.ZipFile(io.BytesIO(b"".join(res.streaming_content))) as z:
            self.assertEqual(z.read("dump.sql"), b"SELECT 42;")
