"""The features added to match the operator's other platform: one or more tests for each."""
import asyncio
import json
import logging
from datetime import timedelta
from decimal import Decimal
from io import BytesIO
from types import SimpleNamespace
from unittest import mock

from django.contrib.auth import get_user_model
from django.core import mail  # noqa: F401
from django.test import SimpleTestCase, TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from audit.models import AuditEvent
from billing.models import Plan, Subscription
from branding.models import ContactMessage, PlatformConfig, SourceStack, StackConfig
from environments import backup_storage
from environments.models import AlertRule, BackupCopy, BackupRecord, Deployment, Domain, Environment, Secret, UptimeCheck
from infrastructure.models import BackupStorage, DeploymentRegion, Server, ServerSample
from notifications.models import Notification
from projects.models import GitHubInstallation, Project, ProjectMember
from support.models import Ticket
from workspaces.models import Workspace

User = get_user_model()
SHA, OLD = "a" * 40, "b" * 40


class Base(TestCase):
    def setUp(self):
        from django.core.cache import cache

        cache.clear()
        self.owner = User.objects.create_user("owner@example.com", "password12345")
        self.staff = User.objects.create_user("boss@example.com", "password12345", is_staff=True, is_superuser=True)
        self.ws = Workspace.objects.create(name="W", owner=self.owner)
        self.server = Server.objects.create(name="s1", provider="other", region="eu", hostname_or_ip="203.0.113.5", total_cpu=8, total_ram_mb=32768, total_disk_gb=500)
        self.plan = self.make_plan()
        self.project = Project.objects.create(workspace=self.ws, name="Shop", stack="node", database="none")
        ProjectMember.objects.create(project=self.project, user=self.owner, role="owner")
        self.sub = Subscription.objects.create(project=self.project, plan=self.plan, status="active", billing_period="monthly")
        self.env = Environment.objects.create(project=self.project, kind="production", branch="main", server=self.server, status="running")
        self.api = APIClient(); self.api.force_authenticate(self.owner)
        self.boss = APIClient(); self.boss.force_authenticate(self.staff)

    def make_plan(self, **kw):
        return Plan.objects.create(**{**dict(name="P", stack="any", production_cpu=1, production_ram_mb=1024, production_workers=0, staging_cpu=1, staging_ram_mb=1024, storage_gb=10, included_staging_count=1,
                                             backup_retention_daily=7, backup_retention_weekly=4, scheduled_backups_per_day=1, price_monthly_cents=1000, price_annual_cents=10000), **kw})

    def payload(self, **kw):
        return {**dict(name="New", stack="node", stack_version="22", database="none", plan_id=str(self.plan.id), billing_period="monthly", start_trial=False, installation_id="manual-x",
                       repo_full_name="a/b", default_branch="main", staging_branches=[]), **kw}

    def github(self):
        return GitHubInstallation.objects.create(project=self.project, installation_id="42", repo_full_name="acme/shop")


class PaymentFirstTests(Base):
    def create(self, **kw):
        with mock.patch("environments.tasks.run_deployment") as run, self.captureOnCommitCallbacks(execute=True):
            res = self.api.post("/api/projects/", self.payload(**kw), format="json")
        return res, run

    def test_no_trial_means_nothing_runs_until_it_is_paid(self):
        res, run = self.create()
        self.assertEqual(res.status_code, 201, res.data)
        sub = Subscription.objects.get(project_id=res.data["id"])
        self.assertEqual(sub.status, "awaiting_payment")
        self.assertFalse(run.delay.called)
        env = sub.project.environments.get()
        self.assertEqual(self.api.post(f"/api/environments/{env.id}/deploy/").status_code, 402)

        from billing.webhooks import PaymentWebhookView
        with mock.patch("environments.tasks.run_deployment") as run, self.captureOnCommitCallbacks(execute=True):
            PaymentWebhookView()._on_invoice_paid(sub, SimpleNamespace(period_end=None, event_id="e", event_type="invoice_paid", provider_subscription_id="", raw={}, amount_cents=1000))
        sub.refresh_from_db()
        self.assertEqual(sub.status, "active")
        self.assertTrue(run.delay.called)

    def test_a_free_plan_starts_at_once(self):
        free = self.make_plan(name="Free", price_monthly_cents=0, price_annual_cents=0)
        res, run = self.create(plan_id=str(free.id))
        self.assertEqual(Subscription.objects.get(project_id=res.data["id"]).status, "active")
        self.assertTrue(run.delay.called)

    def test_only_so_many_trials_at_once(self):
        PlatformConfig.objects.create(max_trial_projects=1)
        self.assertEqual(self.create(start_trial=True)[0].status_code, 201)
        self.assertEqual(self.create(start_trial=True)[0].status_code, 400)

    def test_never_paid_is_reminded_then_removed(self):
        from billing.tasks import _remove_never_paid

        sub = Subscription.objects.get(project_id=self.create()[0].data["id"])
        Subscription.objects.filter(pk=sub.pk).update(created_at=timezone.now() - timedelta(days=4, hours=1))
        _remove_never_paid(); _remove_never_paid()
        self.assertEqual(Notification.objects.filter(project=sub.project, title__startswith="Pay within 3 days").count(), 1)
        Subscription.objects.filter(pk=sub.pk).update(created_at=timezone.now() - timedelta(days=7, hours=1))
        _remove_never_paid()
        self.assertIsNotNone(Project.objects.get(pk=sub.project_id).deleted_at)
        self.assertIsNone(Project.objects.get(pk=self.project.pk).deleted_at)


class VersionTests(Base):
    def setUp(self):
        super().setUp()
        self.old = Deployment.objects.create(environment=self.env, git_commit_sha=OLD, status="succeeded", triggered_by="push", image_ref="runcify/x:1", commit_message="first")
        self.now = Deployment.objects.create(environment=self.env, git_commit_sha=SHA, status="succeeded", triggered_by="push", image_ref="runcify/x:2", commit_message="second")

    def test_go_back_uses_the_old_image_and_tells_the_team(self):
        url = f"/api/environments/{self.env.id}/deployments/%s/return/"
        self.assertEqual(self.api.post(url % self.now.id).status_code, 409)
        engine = mock.Mock(); engine.reuse.return_value = SimpleNamespace(image_ref="runcify/x:1", container_ref="c")
        engine.healthcheck.return_value = True
        with mock.patch("environments.tasks.get_engine", return_value=engine), self.captureOnCommitCallbacks(execute=True):
            res = self.api.post(url % self.old.id)
        self.assertEqual(res.status_code, 202, res.data)
        made = Deployment.objects.get(pk=res.data["id"])
        self.assertEqual((made.triggered_by, made.git_commit_sha, made.reuse_image), ("version", OLD, "runcify/x:1"))

    def test_image_gone_means_a_normal_build(self):
        from environments.tasks import start_version

        engine = mock.Mock(); engine.reuse.return_value = None
        self.old.reuse_image = "gone"
        start_version(engine, self.env, self.old, OLD)
        engine.deploy.assert_called_once_with(self.env, OLD)

    def test_deploy_a_chosen_commit(self):
        url = f"/api/environments/{self.env.id}/deploy/"
        self.assertEqual(self.api.post(url, {"commit": "abc1234"}, format="json").status_code, 409)  # not connected to GitHub
        self.github()
        self.assertEqual(self.api.post(url, {"commit": "--upload-pack=x"}, format="json").status_code, 400)
        with mock.patch("environments.views.get_commit", return_value={"sha": OLD, "message": "m", "author": "a", "url": "", "date": ""}) as get, mock.patch("environments.tasks.run_deployment"):
            res = self.api.post(url, {"commit": "bbbbbbb"}, format="json")
        self.assertEqual(res.status_code, 202, res.data)
        self.assertEqual((res.data["git_commit_sha"], res.data["triggered_by"]), (OLD, "commit"))
        self.assertEqual(get.call_args.kwargs["sha"], "bbbbbbb")

    def test_list_can_be_searched_and_filtered(self):
        Deployment.objects.create(environment=self.env, git_commit_sha="c" * 40, status="failed", triggered_by="push", commit_message="broken")
        url = f"/api/environments/{self.env.id}/deployments/"
        self.assertEqual([d["commit_message"] for d in self.api.get(url, {"status": "failed"}).data["results"]], ["broken"])
        self.assertEqual([d["commit_message"] for d in self.api.get(url, {"q": "bbbb"}).data["results"]], ["first"])
        self.assertEqual(self.api.get(url, {"page_size": 1}).data["count"], 3)

    def test_strangers_see_nothing(self):
        other = APIClient(); other.force_authenticate(User.objects.create_user("x@example.com", "password12345"))
        for path in ("deployments/", "commits/"):
            self.assertEqual(other.get(f"/api/environments/{self.env.id}/{path}").status_code, 404)
        self.assertEqual(other.post(f"/api/environments/{self.env.id}/deployments/{self.old.id}/return/").status_code, 404)
        self.assertEqual(other.post(f"/api/environments/{self.env.id}/outgoing-mail/", {"value": True}, format="json").status_code, 404)


class GitHubTests(Base):
    def test_every_page_of_repositories(self):
        from github_integration import client

        pages = {1: [{"full_name": f"a/{i}"} for i in range(100)], 2: [{"full_name": "a/last"}]}
        with mock.patch.object(client, "installation_access_token", return_value="t"), mock.patch.object(client, "_github_request", side_effect=lambda *a, **k: {"repositories": pages[k["params"]["page"]]}):
            found = client.list_installation_repos("1")
        self.assertEqual((len(found), found[-1]["full_name"]), (101, "a/last"))

    def test_repository_in_an_organization_and_the_token_stays_here(self):
        with mock.patch("github_integration.views.exchange_oauth_code", return_value="gho_secret") as exchange, mock.patch("github_integration.views.list_owners", return_value=["me", "acme"]), \
                mock.patch("github_integration.access.connect", return_value=[]), mock.patch("github_integration.access.take_state", return_value=True):
            res = self.api.post("/api/github/owners/", {"code": "c", "state": "s"}, format="json")
        self.assertEqual(res.data["owners"], ["me", "acme"])
        self.assertNotIn("gho_secret", json.dumps(res.data))
        with mock.patch("github_integration.views.create_repo_from_template", return_value={"full_name": "acme/new"}) as make, mock.patch("github_integration.client.repo_installation", return_value=None):
            body = {"handle": res.data["handle"], "template_repo": "t/t", "repo_name": "new", "owner": "acme"}
            self.assertEqual(self.api.post("/api/github/create-repo/", body, format="json").status_code, 201)
            self.assertEqual((make.call_args.kwargs["token"], make.call_args.kwargs["new_owner"]), ("gho_secret", "acme"))
            self.assertEqual(self.boss.post("/api/github/create-repo/", body, format="json").status_code, 503)  # somebody else's handle
        self.assertEqual(exchange.call_count, 1)


class SafeModeTests(Base):
    def vars(self, env):
        from deployment_engine.docker_engine import DockerEngine

        return DockerEngine()._full_env(env)

    def test_a_staging_cannot_mail_unless_allowed(self):
        staging = Environment.objects.create(project=self.project, kind="staging", branch="s", server=self.server)
        for env in (staging, self.env):
            Secret.objects.create(environment=env, key="DISABLE_EMAIL", value="0")
            Secret.objects.create(environment=env, key="APP_ENV", value="mine")
        got = self.vars(staging)
        self.assertEqual((got["DISABLE_EMAIL"], got["DISABLE_CRON"], got["APP_ENV"], got["ENVIRONMENT"]), ("1", "1", "mine", "staging"))
        self.assertEqual(self.vars(self.env)["DISABLE_EMAIL"], "0")
        self.assertNotIn("IS_STAGING", self.vars(self.env))
        res = self.api.post(f"/api/environments/{staging.id}/outgoing-mail/", {"value": True}, format="json")
        self.assertEqual(res.status_code, 200, res.data)
        staging.refresh_from_db()
        self.assertEqual(self.vars(staging)["DISABLE_EMAIL"], "0")

    def test_only_public_names_reach_the_build(self):
        from deployment_engine.docker_engine import DockerEngine

        for key in ("VITE_API", "NEXT_PUBLIC_X", "DATABASE_PASSWORD"):
            Secret.objects.create(environment=self.env, key=key, value="v")
        self.assertEqual(set(DockerEngine()._build_variables(self.env)), {"VITE_API", "NEXT_PUBLIC_X"})


class AlertTests(Base):
    def test_slow_answers_and_recovery(self):
        from environments.monitoring import _evaluate_response

        rule = AlertRule.objects.create(environment=self.env, metric="response", threshold=1000)
        for _ in range(3):
            UptimeCheck.objects.create(environment=self.env, ok=True, response_ms=1500)
        _evaluate_response(self.env); _evaluate_response(self.env)
        self.assertEqual(Notification.objects.filter(kind="alert_triggered").count(), 1)
        for _ in range(3):
            UptimeCheck.objects.create(environment=self.env, ok=True, response_ms=100)
        _evaluate_response(self.env)
        rule.refresh_from_db()
        self.assertFalse(AlertRule.objects.get(pk=rule.pk).firing)

    def certificate(self, days):
        from cryptography import x509
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import ec
        from cryptography.x509.oid import NameOID

        key, name, now = ec.generate_private_key(ec.SECP256R1()), x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "shop.example.com")]), timezone.now()
        made = x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key()).serial_number(1).not_valid_before(now - timedelta(days=90)).not_valid_after(now + timedelta(days=days, hours=1)).sign(key, hashes.SHA256())
        return made.public_bytes(serialization.Encoding.PEM).decode()

    def test_a_certificate_is_warned_about_once_per_step(self):
        from environments.monitoring import check_certificates

        d = Domain.objects.create(environment=self.env, hostname="shop.example.com", kind="custom", ssl_source="custom", custom_certificate_pem=self.certificate(6))
        self.assertEqual((check_certificates(), check_certificates()), (1, 0))
        d.refresh_from_db(); self.assertEqual(d.ssl_warned_days, 7)
        d.custom_certificate_pem = self.certificate(2); d.save()
        self.assertEqual(check_certificates(), 1)
        d.custom_certificate_pem = self.certificate(80); d.save()
        self.assertEqual(check_certificates(), 0)
        d.refresh_from_db(); self.assertIsNone(d.ssl_warned_days)

    def test_a_busy_server_is_reported_once(self):
        from infrastructure.tasks import check_server_load

        engine = mock.Mock(); engine.host_load.return_value = {"cpu": 97, "ram": 40, "disk": 30}
        with mock.patch("deployment_engine.adapter.get_engine", return_value=engine), mock.patch("infrastructure.tasks.alert_operator") as tell:
            for _ in range(5):
                check_server_load()
            self.assertEqual(tell.call_count, 1)
            self.assertIn("CPU", tell.call_args.args[0])
            engine.host_load.return_value = {"cpu": 5, "ram": 40, "disk": 30}
            check_server_load()
        self.server.refresh_from_db()
        self.assertIsNone(self.server.last_load_alert_at)
        self.assertEqual(ServerSample.objects.count(), 6)

    def test_a_staging_that_fills_the_disk_is_stopped(self):
        from environments.maintenance import _far_over_storage

        staging = Environment.objects.create(project=self.project, kind="staging", branch="s", server=self.server, status="running")
        engine = mock.Mock(); engine.get_metrics.return_value = SimpleNamespace(disk_used_gb=15.0)
        self.assertFalse(_far_over_storage(engine, staging, self.plan))
        engine.get_metrics.return_value = SimpleNamespace(disk_used_gb=21.0)
        self.assertTrue(_far_over_storage(engine, staging, self.plan))
        staging.refresh_from_db(); self.assertEqual(staging.status, "sleeping")


class BackupPlacesTests(Base):
    def setUp(self):
        super().setUp()
        import shutil
        import tempfile

        self.dir = tempfile.mkdtemp(); self.addCleanup(shutil.rmtree, self.dir, True)
        PlatformConfig.objects.create(backup_target="local_directory", backup_local_directory=self.dir + "/main")
        self.places = [BackupStorage.objects.create(name=n, kind="local_directory", directory=f"{self.dir}/{n}") for n in ("one", "two")]
        data = b"the backup"
        key, size = backup_storage.get_backup_storage(PlatformConfig.objects.first()).save(self.env, data)
        self.backup = BackupRecord.objects.create(environment=self.env, kind="manual", storage_key=key, size_bytes=size, checksum=backup_storage.checksum(data))

    def files(self):
        import os

        return sorted(f"{os.path.relpath(d, self.dir).split('/')[0]}" for d, _, names in os.walk(self.dir) for _n in names)

    def test_copied_everywhere_read_from_a_copy_and_removed_everywhere(self):
        from environments.tasks import copy_backups_to_extra_storages, purge_deleted_project_backups, verify_extra_copies

        self.assertEqual((copy_backups_to_extra_storages(), copy_backups_to_extra_storages()), (2, 0))
        self.assertEqual(self.files(), ["main", "one", "two"])
        self.assertEqual(verify_extra_copies(), 2)
        import os
        os.remove(self.backup.storage_key)
        self.assertEqual(backup_storage.read_backup(PlatformConfig.objects.first(), self.backup), b"the backup")
        self.project.soft_delete()
        self.assertEqual(purge_deleted_project_backups(), 0)  # kept for 30 days
        Project.objects.filter(pk=self.project.pk).update(deleted_at=timezone.now() - timedelta(days=31))
        self.assertEqual(purge_deleted_project_backups(), 1)
        self.assertEqual(self.files(), [])
        self.assertFalse(BackupRecord.objects.exists())

    def test_two_backups_in_one_second_do_not_overwrite_each_other(self):
        place = backup_storage.open_storage(self.places[0])
        first, second = place.save(self.env, b"1")[0], place.save(self.env, b"2")[0]
        self.assertEqual((place.read(first), place.read(second)), (b"1", b"2"))

    def test_a_damaged_copy_is_made_again(self):
        from environments.tasks import copy_backups_to_extra_storages, verify_extra_copies

        copy_backups_to_extra_storages()
        copy = BackupCopy.objects.first()
        open(copy.storage_key, "wb").write(b"junk")
        self.assertEqual(verify_extra_copies(), 1)
        self.assertEqual(copy_backups_to_extra_storages(), 1)

    def test_a_broken_storage_does_not_stop_the_other_and_is_reported_once(self):
        from environments.tasks import copy_backups_to_extra_storages

        BackupStorage.objects.filter(name="one").update(kind="sftp", directory="")
        with mock.patch("environments.tasks.alert_operator") as tell:
            self.assertEqual(copy_backups_to_extra_storages(), 1)
            copy_backups_to_extra_storages()
        self.assertEqual(tell.call_count, 1)


class SftpTests(TestCase):
    """Against a real SFTP server (asyncssh) on this machine."""

    def setUp(self):
        import shutil
        import tempfile
        import threading

        import asyncssh

        self.dir = tempfile.mkdtemp(); self.addCleanup(shutil.rmtree, self.dir, True)
        root, ready, box = self.dir, threading.Event(), self.__dict__

        class Server(asyncssh.SSHServer):
            def password_auth_supported(self):
                return True

            def validate_password(self, username, password):
                return (username, password) == ("backup", "right")

        async def serve():
            box["stop"] = asyncio.Event()
            box["loop"] = asyncio.get_running_loop()
            listener = await asyncssh.listen("127.0.0.1", 0, server_factory=Server, server_host_keys=[asyncssh.generate_private_key("ssh-ed25519")], sftp_factory=lambda chan: asyncssh.SFTPServer(chan, chroot=root))
            box["port"] = listener.get_port()
            ready.set()
            await box["stop"].wait()
            listener.close()

        thread = threading.Thread(target=lambda: asyncio.run(serve()), daemon=True); thread.start()
        self.assertTrue(ready.wait(40))
        self.addCleanup(lambda: (self.loop.call_soon_threadsafe(self.stop.set), thread.join(5)))
        self.place = BackupStorage.objects.create(name="far", kind="sftp", host="127.0.0.1", port=self.port, username="backup", password="right", directory="/backups")

    def test_round_trip_and_the_server_is_remembered(self):
        import os

        backup_storage.try_storage(self.place)
        self.place.refresh_from_db()
        self.assertTrue(self.place.host_key.startswith("ssh-ed25519 "))
        storage = backup_storage.open_storage(self.place)
        big = os.urandom(3_000_000)
        key, _ = storage.save(SimpleNamespace(id="e1", project_id="p1", project=SimpleNamespace(id="p1"), kind="production"), big)
        on_disk = open(self.dir + key, "rb").read()
        self.assertNotIn(big[:100], on_disk)  # encrypted before it leaves
        self.assertEqual(storage.read(key), big)
        self.assertFalse([n for _, _, names in os.walk(self.dir) for n in names if n.endswith(".part")])
        storage.delete(key); storage.delete(key)

    def test_another_server_under_the_same_name_is_refused(self):
        import asyncssh

        self.place.host_key = asyncssh.generate_private_key("ssh-ed25519").export_public_key().decode()
        with self.assertRaisesMessage(backup_storage.BackupStorageError, "different identity"):
            backup_storage.try_storage(self.place)

    def test_wrong_password_is_said_plainly(self):
        self.place.password = "wrong"
        with self.assertRaisesMessage(backup_storage.BackupStorageError, "refused the user name"):
            backup_storage.try_storage(self.place)


class CloneTests(Base):
    def clone(self, **body):
        with mock.patch("environments.tasks.run_deployment"), mock.patch("environments.tasks.fill_clone.apply_async") as fill, self.captureOnCommitCallbacks(execute=True):
            return self.api.post(f"/api/projects/{self.project.id}/clone/", body, format="json"), fill

    def test_with_data_and_another_version(self):
        GitHubInstallation.objects.create(project=self.project, installation_id="manual-1", repo_full_name="a/b")
        backup = BackupRecord.objects.create(environment=self.env, kind="manual", storage_key="k", size_bytes=1)
        res, fill = self.clone(name="Copy", backup_id=str(backup.id), stack_version="20")
        self.assertEqual(res.status_code, 201, res.data)
        self.assertEqual(Project.objects.get(pk=res.data["id"]).stack_version, "20")
        self.assertEqual(fill.call_args.kwargs["args"][1], str(backup.id))
        other = Environment.objects.create(project=Project.objects.create(workspace=self.ws, name="Other", stack="node"), kind="production", branch="main")
        foreign = BackupRecord.objects.create(environment=other, kind="manual", storage_key="k", size_bytes=1)
        self.assertEqual(self.clone(backup_id=str(foreign.id))[0].status_code, 404)

    def test_an_odoo_database_keeps_its_version(self):
        Project.objects.filter(pk=self.project.pk).update(stack="odoo", stack_version="17", database="postgres")
        GitHubInstallation.objects.create(project=self.project, installation_id="manual-1", repo_full_name="a/b")
        backup = BackupRecord.objects.create(environment=self.env, kind="manual", storage_key="k", size_bytes=1)
        self.assertEqual(self.clone(backup_id=str(backup.id), stack_version="18")[0].status_code, 409)

    def test_filled_after_the_first_deploy(self):
        from environments.tasks import fill_clone

        with mock.patch("environments.long_ops._perform") as run:
            fill_clone.apply(args=[str(self.env.id), "b", None])
            self.assertEqual(run.call_args.args[0], "fill_clone")
        Environment.objects.filter(pk=self.env.pk).update(status="failed")
        with mock.patch("environments.long_ops._perform") as run:
            fill_clone.apply(args=[str(self.env.id), "b", None])
            self.assertFalse(run.called)
        self.assertTrue(Notification.objects.filter(title__contains="not copied").exists())


class OwnStackTests(Base):
    def setUp(self):
        super().setUp()
        self.own = SourceStack.objects.create(key="erp", label="My ERP", repo_full_name="me/erp", token="ghp_x", versions={"2.0": "release", "1.0": "main"}, app_port=9000)

    def test_hidden_until_it_is_ready_then_usable(self):
        body = self.payload(stack="source:erp", stack_version="2.0", start_trial=True)
        names = lambda client: [s["stack"] for s in client.get("/api/branding/stacks/").data["results"]]
        self.assertNotIn("source:erp", names(self.api))
        self.assertIn("source:erp", names(self.boss))
        self.assertEqual(self.api.post("/api/projects/", body, format="json").status_code, 400)
        SourceStack.objects.update(staff_only=False)
        self.assertEqual(self.api.post("/api/projects/", {**body, "stack_version": "9"}, format="json").status_code, 400)
        res = self.api.post("/api/projects/", body, format="json")
        self.assertEqual(res.status_code, 201, res.data)
        project = Project.objects.get(pk=res.data["id"])
        self.assertEqual((project.stack, project.source_stack, project.stack_version, project.database, project.runtime_config.app_port), ("dockerfile", self.own, "2.0", "postgres", 9000))
        self.assertNotIn("ghp_x", json.dumps(res.data, default=str))

    def test_bad_definitions_are_refused(self):
        from django.core.exceptions import ValidationError

        for change in ({"repo_full_name": "x"}, {"versions": {}}, {"versions": {"1": "--upload-pack=x"}}, {"addons_path": "/a b"}, {"addons_path": "/a/../etc"}, {"database": "oracle"}):
            with self.assertRaises(ValidationError, msg=str(change)):
                SourceStack(**{**dict(key="k", label="l", repo_full_name="a/b", versions={"1": "main"}), **change}).clean()

    def test_a_stack_can_be_staff_only_or_bound_to_regions(self):
        eu = DeploymentRegion.objects.create(code="eu", label="EU", is_active=True); DeploymentRegion.objects.create(code="us", label="US", is_active=True)
        cfg = StackConfig.objects.filter(stack="node").first() or StackConfig.objects.create(stack="node", label="Node", versions=["22"], allowed_database_keys=[], default_database_key="none")
        StackConfig.objects.filter(pk=cfg.pk).update(is_active=True, staff_only=True)
        self.assertEqual(self.api.post("/api/projects/", self.payload(), format="json").status_code, 400)
        StackConfig.objects.filter(pk=cfg.pk).update(staff_only=False); cfg.regions.add(eu)
        self.assertEqual(self.api.post("/api/projects/", self.payload(region="us"), format="json").status_code, 400)
        self.assertEqual(self.api.post("/api/projects/", self.payload(), format="json").status_code, 201)


class StaffTests(Base):
    def test_server_buttons_need_a_superuser(self):
        helper = APIClient(); helper.force_authenticate(User.objects.create_user("help@example.com", "password12345", is_staff=True))
        url = f"/api/operator/servers/{self.server.id}/"
        self.assertEqual(helper.post(url + "drain/").status_code, 403)
        self.assertEqual(self.api.post(url + "drain/").status_code, 403)
        self.assertTrue(self.boss.post(url + "drain/").data["draining"])
        self.assertFalse(self.boss.post(url + "resume/").data["draining"])
        self.assertEqual(self.boss.post(url + "explode/").status_code, 400)
        self.assertEqual(self.boss.post(url + "region/", {"region": "nowhere"}, format="json").status_code, 400)
        DeploymentRegion.objects.create(code="us", label="US")
        self.assertEqual(self.boss.post(url + "region/", {"region": "us"}, format="json").data["region"], "us")
        self.assertEqual(self.boss.post("/api/operator/dns/", {"action": "test"}, format="json").status_code, 409)
        self.assertEqual(helper.get("/api/operator/logs/").status_code, 403)

    def test_a_size_of_its_own(self):
        from deployment_engine.docker_engine import _cpus, _memory_mb

        url = f"/api/operator/projects/{self.project.id}/env/{self.env.id}/size/"
        self.assertEqual(self.boss.post(url, {"ram_mb": 3000, "cpu": "1.5"}, format="json").status_code, 200)
        self.env.refresh_from_db()
        self.assertEqual((_memory_mb(self.env), _cpus(self.env)), (3000, "1.5"))
        self.assertEqual(self.server.allocated_ram_mb(), 3000)
        for bad in ({"ram_mb": 5}, {"cpu": "NaN"}, {"cpu": "x"}, {"ram_mb": 9999999}):
            self.assertEqual(self.boss.post(url, bad, format="json").status_code, 400, bad)
        self.boss.post(url, {}, format="json")
        self.env.refresh_from_db()
        self.assertEqual(_memory_mb(self.env), 1024)

    def test_contact_messages_are_answered_by_mail(self):
        m = ContactMessage.objects.create(name="A", email="a@example.com", message="hello there")
        url = f"/api/operator/contact/{m.id}/"
        self.assertEqual(self.boss.post(url, {}, format="json").status_code, 400)
        with mock.patch("branding.email_delivery.send_platform_email", return_value=True) as send:
            self.assertEqual(self.boss.post(url, {"body": "Hi"}, format="json").status_code, 200)
        self.assertEqual(send.call_args.args[0], "a@example.com")
        self.assertEqual(self.boss.get("/api/operator/contact/").data["results"], [])

    def test_quiet_tickets_close(self):
        from support.tasks import close_quiet_tickets

        old, new = (Ticket.objects.create(user=self.owner, subject=s, status="answered") for s in ("old", "new"))
        Ticket.objects.filter(pk=old.pk).update(updated_at=timezone.now() - timedelta(days=8))
        self.assertEqual(close_quiet_tickets(), 1)
        new.refresh_from_db(); self.assertEqual(new.status, "answered")

    def test_signed_in_as_a_customer_staff_cannot_pay_or_delete(self):
        from accounts.impersonation import create_impersonation_code

        tokens = APIClient().post("/api/auth/impersonate/exchange/", {"code": create_impersonation_code(self.owner.pk)}, format="json").data
        client = APIClient(); client.credentials(HTTP_AUTHORIZATION=f"Bearer {tokens['access']}")
        self.assertEqual(client.get(f"/api/projects/{self.project.id}/").status_code, 200)
        self.assertEqual(client.delete(f"/api/projects/{self.project.id}/").status_code, 403)
        self.assertEqual(client.post(f"/api/projects/{self.project.id}/delete-request/").status_code, 403)
        self.assertEqual(client.post(f"/api/billing/subscriptions/{self.sub.id}/checkout/").status_code, 403)
        fresh = APIClient().post("/api/auth/refresh/", {"refresh": tokens["refresh"]}, format="json")
        if fresh.status_code == 200:
            client.credentials(HTTP_AUTHORIZATION=f"Bearer {fresh.data['access']}")
            self.assertEqual(client.delete(f"/api/projects/{self.project.id}/").status_code, 403)
        else:
            self.fail(f"refresh answered {fresh.status_code}")


class LogTests(SimpleTestCase):
    def test_secrets_never_reach_the_log_store(self):
        from core.platform_logs import redact

        for text, secret in [("password=hunter22", "hunter22"), ('{"token": "abc123xyz"}', "abc123xyz"), ("postgres://u:pa55word@db/x", "pa55word"), ("Authorization: Bearer abcdef123", "abcdef123"),
                             ("clone with ghp_ABCDEFGHIJKLMNOPQRSTUVWX", "ghp_ABC"), ("-----BEGIN PRIVATE KEY-----\nMIIabc\n-----END PRIVATE KEY-----", "MIIabc")]:
            self.assertNotIn(secret, redact(text), text)
        self.assertEqual(redact("deployed shop in 12s"), "deployed shop in 12s")

    def test_a_log_store_that_is_away_never_disturbs_the_app(self):
        from core import platform_logs

        handler = platform_logs.SharedHandler()
        with mock.patch.object(platform_logs, "_client", side_effect=ConnectionError) as client:
            for _ in range(3):
                handler.emit(logging.LogRecord("x", logging.INFO, "f", 1, "hi", (), None))
        self.assertEqual(client.call_count, 1)


class ContaboTests(SimpleTestCase):
    def test_create_reads_and_deletes(self):
        from infrastructure.cloud import ContaboClient, ProvisioningError

        calls = []

        def request(method, url, **kw):
            calls.append((method, url.split("/v1")[1], kw.get("json")))
            data = {"images": [{"name": "ubuntu-24.04", "imageId": "img"}]}.get(url.rsplit("/", 1)[1], [{"instanceId": 7, "status": "running", "cpuCores": 4, "ramMb": 8192, "diskMb": 204800, "ipConfig": {"v4": {"ip": "203.0.113.9"}}}])
            return SimpleNamespace(status_code=200, text="x", json=lambda: {"data": data})

        with self.assertRaises(ProvisioningError):
            ContaboClient("only:three:parts")
        client = ContaboClient("id:secret:user:pa:ss")
        self.assertEqual(client.credential[3], "pa:ss")
        with mock.patch("infrastructure.cloud.requests.request", request), mock.patch("infrastructure.cloud.requests.post", return_value=SimpleNamespace(status_code=200, json=lambda: {"access_token": "t"})):
            self.assertEqual(client.create(label="x", region="EU", type_id="V45", root_pass="", public_key="", user_data="u"), {"id": 7})
            self.assertEqual(client.get(7), {"status": "running", "ipv4": ["203.0.113.9"]})
            self.assertEqual(client.machine_specs(7)["disk_gb"], 200)
            client.delete(7)
        self.assertEqual(calls[-1][:2], ("POST", "/compute/instances/7/cancel"))
        self.assertEqual(calls[1][2]["userData"], "u")


class MailGuardTurnsTests(TestCase):
    def test_two_deploys_at_once_set_the_firewall_one_after_the_other(self):
        import threading
        import time as clock
        from types import SimpleNamespace

        from deployment_engine.docker_engine import DockerEngine

        engine, inside, most = DockerEngine.__new__(DockerEngine), [], []

        def slow(env):
            inside.append(env)
            most.append(len(inside))
            clock.sleep(0.3)
            inside.remove(env)
            return True

        engine._guard_mail = slow
        threads = [threading.Thread(target=engine.guard_mail, args=(SimpleNamespace(server_id="turns", n=n),)) for n in range(3)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(most, [1, 1, 1])
