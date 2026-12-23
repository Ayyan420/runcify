from unittest.mock import MagicMock, patch

from django.contrib.auth import get_user_model
from rest_framework.test import APITestCase

from notifications.models import Notification, NotificationWebhook
from notifications.utils import send_webhooks, webhook_body
from projects.models import Project
from workspaces.models import Workspace

User = get_user_model()
SLACK = "https://hooks.slack.com/services/T000/B000/XXXX"


class WebhookTests(APITestCase):
    def setUp(self):
        self.owner = User.objects.create_user("o@example.com", "password12345")
        self.project = Project.objects.create(workspace=Workspace.objects.create(name="W", owner=self.owner), name="shop")
        self.client.force_authenticate(self.owner)
        self.url = f"/api/projects/{self.project.id}/webhooks/"

    def add(self, url=SLACK, kind="slack"):
        with patch("environments.monitoring._is_public_host", return_value=True):
            return self.client.post(self.url, {"kind": kind, "url": url, "label": "ops"}, format="json")

    def test_add_hides_address_and_rejects_private_or_http(self):
        r = self.add()
        self.assertEqual(r.status_code, 201)
        self.assertNotIn("url", r.data)
        self.assertEqual(r.data["host"], "hooks.slack.com")
        self.assertEqual(self.add("http://hooks.slack.com/x").status_code, 400)
        with patch("environments.monitoring._is_public_host", return_value=False):
            r = self.client.post(self.url, {"kind": "generic", "url": "https://10.0.0.1/x"}, format="json")
        self.assertEqual(r.status_code, 400)

    def test_viewer_cannot_add(self):
        viewer = User.objects.create_user("v@example.com", "password12345")
        self.project.members.create(user=viewer, role="viewer")
        self.client.force_authenticate(viewer)
        self.assertEqual(self.add().status_code, 403)

    def test_delivery_shapes_and_status(self):
        n = Notification.objects.create(project=self.project, kind="backup_failed", title="Backup failed", message="disk full")
        self.assertEqual(webhook_body("slack", n)["text"].splitlines()[0], "[shop] Backup failed")
        self.assertIn("content", webhook_body("discord", n))
        self.assertEqual(webhook_body("generic", n)["kind"], "backup_failed")
        hook = NotificationWebhook.objects.create(project=self.project, kind="slack", url=SLACK)
        resp = MagicMock(status_code=200)
        with patch("environments.monitoring._is_public_host", return_value=True), patch("requests.post", return_value=resp) as post:
            self.assertEqual(send_webhooks(n.pk), 1)
        self.assertEqual(post.call_args.kwargs["allow_redirects"], False)
        hook.refresh_from_db()
        self.assertEqual(hook.last_status, "ok 200")

    def test_blocked_when_address_is_private(self):
        n = Notification.objects.create(project=self.project, kind="backup_failed", title="x")
        hook = NotificationWebhook.objects.create(project=self.project, kind="generic", url="https://internal.example/x")
        with patch("environments.monitoring._is_public_host", return_value=False), patch("requests.post") as post:
            self.assertEqual(send_webhooks(n.pk), 0)
        post.assert_not_called()
        hook.refresh_from_db()
        self.assertTrue(hook.last_status.startswith("blocked"))

    def test_test_button_does_not_create_a_notification(self):
        hook_id = self.add().data["id"]
        before = Notification.objects.count()
        with patch("environments.monitoring._is_public_host", return_value=True), patch("requests.post", return_value=MagicMock(status_code=204)):
            r = self.client.post(f"{self.url}{hook_id}/test/")
        self.assertEqual(r.data["last_status"], "ok 204")
        self.assertEqual(Notification.objects.count(), before)

    def test_pause_and_remove(self):
        hook_id = self.add().data["id"]
        r = self.client.patch(f"{self.url}{hook_id}/", {"enabled": False}, format="json")
        self.assertEqual(r.status_code, 200)
        self.assertFalse(r.data["enabled"])
        self.assertEqual(self.client.delete(f"{self.url}{hook_id}/").status_code, 204)
        self.assertEqual(NotificationWebhook.objects.count(), 0)
