from datetime import timedelta
from unittest.mock import Mock

from django.contrib.auth import get_user_model
from django.core import mail
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from accounts import devices
from accounts.models import KnownDevice
from core import heartbeat
from core.models import JobHeartbeat

CHROME_LINUX = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Safari/537.36"
IPHONE = "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1"


class HeartbeatTests(TestCase):
    def test_beat_task_records_and_others_do_not(self):
        heartbeat.on_task_postrun(task=Mock(), state="SUCCESS")
        t = Mock()
        t.name = "billing.tasks.nightly_reconciliation"
        heartbeat.on_task_postrun(task=t, state="SUCCESS")
        other = Mock()
        other.name = "some.adhoc.task"
        heartbeat.on_task_postrun(task=other, state="SUCCESS")
        self.assertEqual(list(JobHeartbeat.objects.values_list("name", flat=True)), ["billing.tasks.nightly_reconciliation"])

    def test_late_jobs_are_reported(self):
        JobHeartbeat.objects.create(name="billing.tasks.nightly_reconciliation", last_run=timezone.now() - timedelta(hours=40))
        JobHeartbeat.objects.create(name="environments.tasks.run_scheduled_backups", last_run=timezone.now() - timedelta(minutes=30))
        self.assertEqual([n for n, _ in heartbeat.stale_jobs()], ["billing.tasks.nightly_reconciliation"])


class DeviceTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user("dev@example.com", "password12345")

    def req(self, ua):
        return Mock(META={"HTTP_USER_AGENT": ua})

    def test_labels(self):
        self.assertEqual(devices.describe(CHROME_LINUX), "Chrome on Linux")
        self.assertEqual(devices.describe(IPHONE), "Safari on iPhone")

    def test_first_device_is_silent_new_one_emails_repeat_is_silent(self):
        self.assertFalse(devices.check(self.user, self.req(CHROME_LINUX)))
        self.assertFalse(devices.check(self.user, self.req(CHROME_LINUX)))
        self.assertEqual(KnownDevice.objects.count(), 1)
        self.assertTrue(devices.check(self.user, self.req(IPHONE)))
        self.assertEqual(KnownDevice.objects.count(), 2)
        self.assertFalse(devices.check(self.user, self.req(IPHONE)))

    def test_login_endpoint_records_the_device(self):
        c = APIClient()
        r = c.post("/api/auth/login/", {"email": "dev@example.com", "password": "password12345"}, format="json", HTTP_USER_AGENT=CHROME_LINUX)
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(KnownDevice.objects.get().label, "Chrome on Linux")

    def test_failure_never_breaks_sign_in(self):
        self.assertFalse(devices.check(self.user, object()))


class NoDomainAddressTests(TestCase):
    def test_server_ip_is_used_when_no_domain_is_set(self):
        from branding.domains import default_environment_domain
        from infrastructure.models import Server

        Server.objects.create(name="s1", provider="manual", region="x", hostname_or_ip="34.120.5.9", status="active", total_cpu=4, total_ram_mb=8192, total_disk_gb=100)
        with self.settings(DEFAULT_ENVIRONMENT_DOMAIN="apps.example.com"):
            self.assertEqual(default_environment_domain(), "34-120-5-9.sslip.io")
        with self.settings(DEFAULT_ENVIRONMENT_DOMAIN="apps.mine.org"):
            self.assertEqual(default_environment_domain(), "apps.mine.org")
