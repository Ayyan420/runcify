from unittest.mock import patch

from django.core.cache import cache
from django.test import Client, override_settings

from audit.models import AuditEvent
from billing.tests import _ProjectFixtureTestCase
from environments.models import Domain, Environment
from environments.waker import wake_environment


@override_settings(WAKE_ON_VISIT=True, ALLOWED_HOSTS=["testserver", "runcify.example.com"])
class WakeOnVisitTests(_ProjectFixtureTestCase):
    def setUp(self):
        super().setUp()
        cache.clear()
        self.env = self.project.environments.get(kind="production")
        Environment.objects.filter(pk=self.env.pk).update(status="sleeping")
        Domain.objects.filter(environment=self.env).update(hostname="napping.example.com")
        self.web = Client()

    def _visit(self, host="napping.example.com"):
        return self.web.get("/", HTTP_HOST=host)

    def test_visit_starts_a_sleeping_site_once_and_shows_a_waiting_page(self):
        with patch("environments.waker.wake_environment.delay") as delay:
            first = self._visit()
            second = self._visit()
        self.assertEqual(first.status_code, 503)
        self.assertIn(b"refresh", first.content)
        self.assertEqual(delay.call_count, 1)  # the second visit does not start it again
        self.assertEqual(second.status_code, 503)

    def test_task_resumes_and_marks_running(self):
        wake_environment(str(self.env.id))
        self.env.refresh_from_db()
        self.assertEqual(self.env.status, "running")
        self.assertTrue(AuditEvent.objects.filter(action="environment.woke").exists())

    def test_unknown_host_is_404_and_platform_host_is_untouched(self):
        self.assertEqual(self._visit("nobody.example.com").status_code, 404)
        self.assertNotEqual(self._visit("runcify.example.com").status_code, 503)

    def test_suspended_project_is_not_woken(self):
        with patch("environments.views._subscription_locked", return_value=True), patch("environments.waker.wake_environment.delay") as delay:
            res = self._visit()
        self.assertEqual(res.status_code, 402)
        delay.assert_not_called()

    def test_off_by_default(self):
        with override_settings(WAKE_ON_VISIT=False), patch("environments.waker.wake_environment.delay") as delay:
            self.web.get("/api/", HTTP_HOST="runcify.example.com")
        delay.assert_not_called()


@override_settings(WAKE_ON_VISIT=True, ALLOWED_HOSTS=[".platform.example.com", "testserver"])
class WildcardHostTests(_ProjectFixtureTestCase):
    def test_platform_hosts_listed_with_a_leading_dot_are_not_treated_as_customer_sites(self):
        res = Client().get("/api/healthz/", HTTP_HOST="api.platform.example.com")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(Client().get("/api/healthz/", HTTP_HOST="platform.example.com").status_code, 200)


class ShellGatewayUrlTests(_ProjectFixtureTestCase):
    """The browser needs an address it can actually reach, not the server's own localhost."""

    def _ticket(self):
        from rest_framework.test import APIClient

        c = APIClient()
        c.force_authenticate(self.project.workspace.owner)
        env = self.project.environments.get(kind="production")
        return c.post(f"/api/environments/{env.id}/shell/ticket/").json()

    @override_settings(TERM_GATEWAY_PUBLIC_URL="wss://paas.example.com/ws/term/")
    def test_production_uses_the_public_wss_address(self):
        self.assertEqual(self._ticket()["ws_url"], "wss://paas.example.com/ws/term/")

    @override_settings(TERM_GATEWAY_PUBLIC_URL="", TERM_GATEWAY_HOST="127.0.0.1", TERM_GATEWAY_PORT=2223)
    def test_local_development_still_uses_the_local_gateway(self):
        self.assertEqual(self._ticket()["ws_url"], "ws://127.0.0.1:2223/")
