from unittest.mock import patch

from django.utils import timezone
from datetime import timedelta
from rest_framework.test import APIClient

from billing.tests import _ProjectFixtureTestCase
from branding.models import PlatformConfig
from environments.maintenance import ACTIVITY_THRESHOLD_BYTES, sleep_idle_environments
from environments.models import Environment


class SleepWakeTests(_ProjectFixtureTestCase):
    def setUp(self):
        super().setUp()
        PlatformConfig.objects.get_or_create()
        self.staging = self.project.environments.get(kind="staging")
        self.production = self.project.environments.get(kind="production")
        for env in (self.staging, self.production):
            Environment.objects.filter(pk=env.pk).update(status="running")

    def _engine(self, total):
        class E:
            stopped = []
            def net_bytes(_s, env): return total
            def stop(_s, env): E.stopped.append(env.id)
            def resume(_s, env): pass
        E.stopped = []
        return E

    def _run(self, total):
        engine = self._engine(total)
        with patch("environments.maintenance.get_engine", return_value=engine()), patch("environments.views.get_engine", return_value=engine()):
            n = sleep_idle_environments()
        return n

    def test_idle_staging_sleeps_but_production_never_does(self):
        Environment.objects.filter(pk=self.staging.pk).update(last_active_at=timezone.now() - timedelta(hours=30), last_net_bytes=1000)
        Environment.objects.filter(pk=self.production.pk).update(last_active_at=timezone.now() - timedelta(hours=300), last_net_bytes=1000)
        self.assertEqual(self._run(1000 + 10), 1)
        self.staging.refresh_from_db(); self.production.refresh_from_db()
        self.assertEqual((self.staging.status, self.production.status), ("sleeping", "running"))

    def test_traffic_keeps_it_awake(self):
        Environment.objects.filter(pk=self.staging.pk).update(last_active_at=timezone.now() - timedelta(hours=30), last_net_bytes=1000)
        self.assertEqual(self._run(1000 + ACTIVITY_THRESHOLD_BYTES + 1), 0)
        self.staging.refresh_from_db()
        self.assertEqual(self.staging.status, "running")
        self.assertLess(timezone.now() - self.staging.last_active_at, timedelta(minutes=1))

    def test_recently_active_is_left_alone_and_zero_hours_disables(self):
        Environment.objects.filter(pk=self.staging.pk).update(last_active_at=timezone.now() - timedelta(hours=2), last_net_bytes=1000)
        self.assertEqual(self._run(1010), 0)
        Environment.objects.filter(pk=self.staging.pk).update(last_active_at=timezone.now() - timedelta(hours=99))
        PlatformConfig.objects.update(staging_sleep_hours=0)
        self.assertEqual(self._run(1010), 0)

    def test_wake_endpoint_starts_a_sleeping_environment(self):
        Environment.objects.filter(pk=self.staging.pk).update(status="sleeping")
        with patch("environments.lifecycle_views.get_engine", return_value=self._engine(0)()):
            res = self.client.post(f"/api/environments/{self.staging.id}/wake/")
        self.assertEqual((res.status_code, res.json()["status"]), (200, "running"))
        self.assertEqual(self.client.post(f"/api/environments/{self.staging.id}/wake/").status_code, 409)

    def test_manual_sleep_refuses_production_and_strangers(self):
        with patch("environments.lifecycle_views.get_engine", return_value=self._engine(0)()):
            self.assertEqual(self.client.post(f"/api/environments/{self.production.id}/sleep/").status_code, 409)
            self.assertEqual(self.client.post(f"/api/environments/{self.staging.id}/sleep/").status_code, 200)
        from django.contrib.auth import get_user_model
        other = APIClient(); other.force_authenticate(get_user_model().objects.create_user("o@example.com", "password12345"))
        self.assertEqual(other.post(f"/api/environments/{self.staging.id}/wake/").status_code, 404)

    def test_restart_stops_and_starts_a_running_environment(self):
        calls = []

        class E:
            def stop(_s, env): calls.append("stop")
            def resume(_s, env): calls.append("resume")

        with patch("environments.lifecycle_views.get_engine", return_value=E()):
            res = self.client.post(f"/api/environments/{self.staging.id}/restart/")
        self.assertEqual((res.status_code, calls), (200, ["stop", "resume"]))
        Environment.objects.filter(pk=self.staging.pk).update(status="sleeping")
        self.assertEqual(self.client.post(f"/api/environments/{self.staging.id}/restart/").status_code, 409)

    def test_restart_when_the_engine_is_down_changes_nothing(self):
        class E:
            def stop(_s, env): raise ConnectionError("down")

        with patch("environments.lifecycle_views.get_engine", return_value=E()):
            res = self.client.post(f"/api/environments/{self.staging.id}/restart/")
        self.assertEqual(res.status_code, 502)
        self.staging.refresh_from_db()
        self.assertEqual(self.staging.status, "running")

    def test_restart_that_cannot_start_is_reported_and_marked_asleep(self):
        class E:
            def stop(_s, env): pass
            def resume(_s, env): raise RuntimeError("boom")

        with patch("environments.lifecycle_views.get_engine", return_value=E()):
            res = self.client.post(f"/api/environments/{self.staging.id}/restart/")
        self.assertEqual(res.status_code, 502)
        self.staging.refresh_from_db()
        self.assertEqual(self.staging.status, "sleeping")


class CoolifyPowerTests(_ProjectFixtureTestCase):
    def test_coolify_engine_can_start_again_and_reports_no_traffic_counter(self):
        from deployment_engine.coolify_engine import CoolifyEngine

        env = self.project.environments.get(kind="staging")
        env.container_ref = "app-uuid"
        engine = CoolifyEngine()
        with patch.object(CoolifyEngine, "_request") as req:
            engine.stop(env)
            engine.resume(env)
        self.assertEqual([c.args for c in req.call_args_list], [("GET", "/applications/app-uuid/stop"), ("GET", "/applications/app-uuid/start")])
        self.assertIsNone(engine.net_bytes(env))
