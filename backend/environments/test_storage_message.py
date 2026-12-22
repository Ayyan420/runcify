from unittest.mock import patch

from django.core.cache import cache
from rest_framework.test import APIClient

from billing.tests import _ProjectFixtureTestCase
from branding.models import PlatformConfig


class BrokenBackupStorageTests(_ProjectFixtureTestCase):
    def setUp(self):
        super().setUp()
        cache.clear()
        PlatformConfig.objects.all().delete()
        PlatformConfig.objects.create(backup_target="s3")  # no credentials anywhere
        self.client = APIClient()
        self.client.force_authenticate(self.project.workspace.owner)
        self.env = self.project.environments.get(kind="production")

    def _backup(self):
        return self.client.post(f"/api/environments/{self.env.id}/backups/", {}, format="json")

    def test_customer_gets_plain_words_not_operator_instructions(self):
        with patch("branding.alerts.alert_operator"):
            res = self._backup()
        self.assertEqual(res.status_code, 400)
        message = res.json()["error"]["message"]
        self.assertNotIn("Integration credentials", message)
        self.assertIn("not available", message)

    def test_operator_is_emailed_the_detail_once_per_hour(self):
        with patch("branding.alerts.alert_operator") as alert:
            self._backup()
            self._backup()
        self.assertEqual(alert.call_count, 1)
        self.assertIn("Integration credentials", alert.call_args.args[1])
