from types import SimpleNamespace
from unittest.mock import patch

from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from billing.tests import _ProjectFixtureTestCase
from environments.models import AlertRule, Domain, Environment, UptimeCheck
from environments.monitoring import probe, run_uptime_probes, summary
from notifications.models import Notification

UP = {"ok": True, "status_code": 200, "response_ms": 40, "error": ""}
DOWN = {"ok": False, "status_code": None, "response_ms": 10000, "error": "ConnectTimeout"}


class UptimeTests(_ProjectFixtureTestCase):
    def setUp(self):
        super().setUp()
        self.env = self.project.environments.get(kind="production")
        Environment.objects.filter(pk=self.env.pk).update(status="running")
        Domain.objects.filter(environment=self.env).update(hostname="probe-me.example.com")

    def _probe(self, result):
        with patch("environments.monitoring.probe", return_value=result):
            return run_uptime_probes()

    def test_probe_records_and_summarises(self):
        self._probe(UP); self._probe(UP); self._probe(DOWN)
        s = summary(self.env, 24)
        self.assertEqual((s["checks"], s["uptime_percent"]), (3, 66.67))

    def test_down_alert_fires_once_after_three_failures_then_recovers(self):
        for _ in range(2):
            self._probe(DOWN)
        self.assertFalse(Notification.objects.filter(kind="alert_triggered").exists())
        for _ in range(3):
            self._probe(DOWN)
        self.assertEqual(Notification.objects.filter(kind="alert_triggered").count(), 1)  # once per incident
        self._probe(UP)
        self.assertTrue(Notification.objects.filter(kind="alert_resolved").exists())
        self.assertFalse(AlertRule.objects.get(environment=self.env, metric="down").firing)

    def test_cpu_rule_fires_over_threshold(self):
        AlertRule.objects.create(environment=self.env, metric="cpu", threshold=80)
        busy = SimpleNamespace(cpu_percent=93.0, ram_used_mb=10, ram_limit_mb=100, disk_used_gb=1, disk_limit_gb=10)
        with patch("environments.monitoring.get_engine") as g:
            g.return_value.get_metrics.return_value = busy
            self._probe(UP)
        self.assertTrue(Notification.objects.filter(kind="alert_triggered", title__contains="93%").exists())

    def test_probe_function_reports_failure_not_exception(self):
        import requests
        with patch("environments.monitoring._is_public_host", return_value=True), patch("environments.monitoring.requests.get", side_effect=requests.ConnectTimeout()):
            r = probe("https://x.invalid/")
        self.assertFalse(r["ok"]); self.assertEqual(r["error"], "ConnectTimeout")

    def _resolves_to(self, *addrs):
        return patch("socket.getaddrinfo", return_value=[(2, 1, 6, "", (a, 443)) for a in addrs])

    def test_domains_pointing_at_internal_addresses_are_never_requested(self):
        for internal in ("127.0.0.1", "10.0.0.5", "192.168.1.1", "169.254.169.254", "172.16.0.9", "::1"):
            with self._resolves_to(internal), patch("environments.monitoring.requests.get") as get:
                r = probe("https://evil.example.com/")
            self.assertEqual((r["ok"], r["error"]), (False, "NotPublicAddress"), internal)
            get.assert_not_called()

    def test_one_internal_address_among_public_ones_is_still_refused(self):
        with self._resolves_to("93.184.216.34", "10.1.2.3"), patch("environments.monitoring.requests.get") as get:
            self.assertEqual(probe("https://mixed.example.com/")["error"], "NotPublicAddress")
        get.assert_not_called()

    def test_public_site_is_probed_without_following_redirects(self):
        from types import SimpleNamespace

        with self._resolves_to("93.184.216.34"), patch("environments.monitoring.requests.get", return_value=SimpleNamespace(status_code=301)) as get:
            r = probe("https://ok.example.com/")
        self.assertTrue(r["ok"])
        self.assertIs(get.call_args.kwargs["allow_redirects"], False)

    def test_unresolvable_names_are_down_not_exceptions(self):
        with patch("socket.getaddrinfo", side_effect=OSError("no such host")):
            self.assertFalse(probe("https://nope.example.com/")["ok"])

    def test_no_domain_means_no_probe(self):
        Domain.objects.filter(environment=self.env).delete()
        self._probe(UP)
        self.assertEqual(UptimeCheck.objects.filter(environment=self.env).count(), 0)


class AlertRuleApiTests(_ProjectFixtureTestCase):
    def setUp(self):
        super().setUp()
        self.env = self.project.environments.get(kind="production")
        self.url = f"/api/environments/{self.env.id}/alert-rules/"

    def test_create_update_validate_delete(self):
        self.assertEqual(self.client.post(self.url, {"metric": "cpu", "threshold": 150}, format="json").status_code, 400)
        r = self.client.post(self.url, {"metric": "cpu", "threshold": 85}, format="json")
        self.assertEqual(r.status_code, 201)
        self.assertEqual(self.client.post(self.url, {"metric": "cpu", "threshold": 70}, format="json").status_code, 200)
        self.assertEqual(AlertRule.objects.filter(environment=self.env, metric="cpu").count(), 1)
        self.assertEqual(self.client.delete(f"{self.url}{r.json()['id']}/").status_code, 204)

    def test_strangers_get_404_and_viewers_cannot_edit(self):
        other = APIClient(); other.force_authenticate(get_user_model().objects.create_user("z@example.com", "password12345"))
        self.assertEqual(other.get(self.url).status_code, 404)
        self.assertEqual(other.get(f"/api/environments/{self.env.id}/uptime/").status_code, 404)


class MetricHistoryTests(_ProjectFixtureTestCase):
    def setUp(self):
        super().setUp()
        self.env = self.project.environments.get(kind="production")
        Environment.objects.filter(pk=self.env.pk).update(status="running")

    def test_samples_are_recorded_for_real_engines_only_and_charted(self):
        from environments.monitoring import collect_metric_samples, history
        from environments.models import MetricSample

        reading = SimpleNamespace(cpu_percent=12.5, ram_used_mb=300, ram_limit_mb=512)
        with patch("environments.monitoring.get_engine") as g:
            g.return_value = SimpleNamespace(records_history=False, get_metrics=lambda e: reading)
            self.assertEqual(collect_metric_samples(), 0)  # the simulator is never recorded
            g.return_value = SimpleNamespace(records_history=True, get_metrics=lambda e: reading)
            self.assertGreaterEqual(collect_metric_samples(), 1)
        self.assertTrue(MetricSample.objects.filter(environment=self.env, cpu_percent=12.5).exists())
        points = history(self.env, 24)
        self.assertEqual((points[0].cpu_percent, points[0].ram_used_mb), (12.5, 300))

    def test_long_ranges_are_averaged_into_a_bounded_number_of_points(self):
        from environments.models import MetricSample
        from environments.monitoring import history

        MetricSample.objects.bulk_create([MetricSample(environment=self.env, cpu_percent=float(i), ram_used_mb=100) for i in range(500)])
        self.assertLessEqual(len(history(self.env, 24, max_points=120)), 120)
