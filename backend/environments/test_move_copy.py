from unittest.mock import patch

from rest_framework.test import APIClient

from billing.tests import _ProjectFixtureTestCase
from deployment_engine.adapter import DeploymentHandle
from environments import long_ops
from environments.models import BackupRecord, Deployment, Environment
from infrastructure.models import DeploymentRegion, Server


class TwoServerEngine:
    """Remembers which data lives on which server, like the Docker engine does with volumes."""

    def __init__(self, fail_on=None):
        self.data, self.running, self.fail_on = {}, set(), fail_on

    def _at(self, env):
        return (env.server.name, str(env.pk))

    def stop_app(self, env):
        self.running.discard(self._at(env))

    def resume(self, env):
        self.running.add(self._at(env))

    def dump_data(self, env):
        return self.data[self._at(env)]

    def deploy(self, env, commit):
        if self.fail_on == "deploy":
            raise RuntimeError("no route to host")
        assert not env.db_ref, "the new server needs a database of its own"
        env.db_ref, env.db_url = f"db-{env.server.name}", "url"
        env.save(update_fields=["db_ref", "db_url"])
        self.data[self._at(env)] = b""
        self.running.add(self._at(env))
        return DeploymentHandle(image_ref="i", container_ref="c")

    def restore_data(self, env, data):
        if self.fail_on == "restore":
            raise RuntimeError("disk full")
        self.data[self._at(env)] = data

    def remove(self, env):
        self.data.pop(self._at(env), None)
        self.running.discard(self._at(env))

    def neutralize(self, env):
        return None


class MoveTests(_ProjectFixtureTestCase):
    def setUp(self):
        super().setUp()
        DeploymentRegion.objects.get_or_create(code="local", defaults={"label": "Local"})
        DeploymentRegion.objects.create(code="far", label="Far away")
        self.far = Server.objects.create(name="far-1", provider="other", region="far", hostname_or_ip="203.0.113.9", total_cpu=8, total_ram_mb=16384, total_disk_gb=200)
        self.prod = self.project.environments.get(kind="production")
        self.project.environments.update(status="running", container_ref="c", db_ref="db-old", db_url="old")
        self.prod.refresh_from_db()
        self.engine = TwoServerEngine()
        for env in self.project.environments.all():
            Deployment.objects.create(environment=env, git_commit_sha="a" * 40, triggered_by="manual", status="succeeded")
            self.engine.data[self.engine._at(env)] = b"orders"
            self.engine.running.add(self.engine._at(env))

    def move(self):
        with patch("environments.long_ops.get_engine", return_value=self.engine):
            return long_ops.run("move", self.prod, self.owner, server_id=str(self.far.pk))

    def test_move_takes_the_data_and_cleans_up_the_old_server(self):
        self.move()
        self.prod.refresh_from_db()
        self.assertEqual((self.prod.server, self.prod.status, self.prod.db_ref), (self.far, "running", "db-far-1"))
        mine = {k: v for k, v in self.engine.data.items() if k[1] == str(self.prod.pk)}
        self.assertEqual(mine, {("far-1", str(self.prod.pk)): b"orders"})
        self.assertTrue(BackupRecord.objects.filter(environment=self.prod, kind="pre_migration").exists())

    def test_a_failed_move_leaves_everything_where_it_was(self):
        for step in ("deploy", "restore"):
            self.engine.fail_on = step
            with self.assertRaisesRegex(RuntimeError, "old server again"):
                self.move()
            self.prod.refresh_from_db()
            self.assertEqual((self.prod.server.name, self.prod.status, self.prod.db_ref, self.prod.db_url), ("local-test-server", "running", "db-old", "old"), step)
            old = ("local-test-server", str(self.prod.pk))
            self.assertEqual(self.engine.data[old], b"orders")
            self.assertIn(old, self.engine.running)
            self.assertNotIn(("far-1", str(self.prod.pk)), self.engine.data)

    def test_region_endpoint(self):
        url = f"/api/projects/{self.project.id}/region/"
        data = self.client.get(url).json()
        self.assertEqual(data["region"], "local")
        self.assertEqual({r["code"]: r["available"] for r in data["regions"]}["far"], True)
        self.assertEqual(self.client.post(url, {"region": "mars"}, format="json").status_code, 400)
        self.assertEqual(self.client.post(url, {"region": "local"}, format="json").status_code, 400)
        with patch("environments.long_ops.get_engine", return_value=self.engine):
            self.assertEqual(self.client.post(url, {"region": "far"}, format="json").status_code, 202)
        self.assertEqual(set(self.project.environments.values_list("server__region", flat=True)), {"far"})

    def test_region_needs_room_and_the_owner(self):
        url = f"/api/projects/{self.project.id}/region/"
        Server.objects.filter(pk=self.far.pk).update(total_ram_mb=512)
        self.assertEqual(self.client.post(url, {"region": "far"}, format="json").status_code, 409)
        from django.contrib.auth import get_user_model

        admin = get_user_model().objects.create_user("adm@example.com", "password12345")
        self.project.members.create(user=admin, role="admin")
        other = APIClient()
        other.force_authenticate(admin)
        self.assertEqual(other.post(url, {"region": "far"}, format="json").status_code, 403)

    def test_copy_data_between_environments(self):
        staging = self.project.environments.get(kind="staging")
        self.engine.data[self.engine._at(staging)] = b"test rows"
        url = f"/api/environments/{staging.id}/copy-data/"
        with patch("environments.long_ops.get_engine", return_value=self.engine):
            res = self.client.post(url, {"source_environment_id": str(self.prod.id)}, format="json")
            self.assertEqual(res.status_code, 200, res.content)
            self.assertEqual(self.engine.data[self.engine._at(staging)], b"orders")
            self.assertTrue(BackupRecord.objects.filter(pk=res.json()["safety_backup_id"], environment=staging).exists())
            # production is never a target, and its data is only the owner's to copy
            self.assertEqual(self.client.post(f"/api/environments/{self.prod.id}/copy-data/", {"source_environment_id": str(staging.id)}, format="json").status_code, 400)
            from django.contrib.auth import get_user_model

            admin = get_user_model().objects.create_user("adm@example.com", "password12345")
            self.project.members.create(user=admin, role="admin")
            other = APIClient()
            other.force_authenticate(admin)
            self.assertEqual(other.post(url, {"source_environment_id": str(self.prod.id)}, format="json").status_code, 403)
        self.assertEqual(Environment.objects.get(pk=staging.pk).status, "running")
