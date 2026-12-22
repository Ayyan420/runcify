from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework.test import APIClient

from support.models import Ticket


class SupportTicketTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.alice = User.objects.create_user("alice@example.com", "password12345")
        self.bob = User.objects.create_user("bob@example.com", "password12345")
        self.a, self.b = APIClient(), APIClient()
        self.a.force_authenticate(self.alice)
        self.b.force_authenticate(self.bob)

    def _open(self, client=None, **extra):
        return (client or self.a).post("/api/support/tickets/", {"subject": "Deploy stuck", "message": "It hangs at BUILDING", **extra}, format="json")

    def test_open_ticket_creates_first_message(self):
        res = self._open()
        self.assertEqual(res.status_code, 201, res.content)
        detail = self.a.get(f"/api/support/tickets/{res.json()['id']}/").json()
        self.assertEqual(len(detail["messages"]), 1)
        self.assertFalse(detail["messages"][0]["is_staff_reply"])

    def test_customers_only_see_their_own_tickets(self):
        tid = self._open().json()["id"]
        self.assertEqual(self.b.get("/api/support/tickets/").json()["results"], [])
        for method, url in (("get", f"/api/support/tickets/{tid}/"), ("post", f"/api/support/tickets/{tid}/reply/"), ("post", f"/api/support/tickets/{tid}/close/")):
            self.assertEqual(getattr(self.b, method)(url, {"body": "hi"}, format="json").status_code, 404)

    def test_cannot_attach_someone_elses_project(self):
        from billing.models import Plan  # noqa: F401  (ensures app registry is loaded)
        from projects.models import Project
        from workspaces.models import Workspace

        ws = Workspace.objects.create(name="B", owner=self.bob)
        project = Project.objects.create(workspace=ws, name="Bobs", stack="node")
        self.assertEqual(self._open(project=str(project.id)).status_code, 400)

    def test_reply_reopens_and_close_takes_rating(self):
        tid = self._open().json()["id"]
        Ticket.objects.filter(pk=tid).update(status="answered")
        self.a.post(f"/api/support/tickets/{tid}/reply/", {"body": "more info"}, format="json")
        self.assertEqual(Ticket.objects.get(pk=tid).status, "open")
        self.assertEqual(self.a.post(f"/api/support/tickets/{tid}/close/", {"rating": 9}, format="json").status_code, 400)
        res = self.a.post(f"/api/support/tickets/{tid}/close/", {"rating": 5}, format="json")
        self.assertEqual((res.json()["status"], res.json()["rating"]), ("closed", 5))

    def test_empty_reply_rejected(self):
        tid = self._open().json()["id"]
        self.assertEqual(self.a.post(f"/api/support/tickets/{tid}/reply/", {"body": "  "}, format="json").status_code, 400)


class AttachmentTests(SupportTicketTests):
    PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 32

    def setUp(self):
        super().setUp()
        import shutil
        from django.test import override_settings

        ov = override_settings(PRIVATE_MEDIA_ROOT="/tmp/runcify-ticket-test")
        ov.enable()
        self.addCleanup(ov.disable)
        self.addCleanup(shutil.rmtree, "/tmp/runcify-ticket-test", True)

    def _file(self, name, data):
        from django.core.files.uploadedfile import SimpleUploadedFile

        return SimpleUploadedFile(name, data)

    def _open_with(self, *files):
        return self.a.post("/api/support/tickets/", {"subject": "Bug", "message": "see screenshot", "files": list(files)}, format="multipart")

    def test_screenshot_is_stored_and_downloadable_by_owner_only(self):
        res = self._open_with(self._file("shot.png", self.PNG))
        self.assertEqual(res.status_code, 201, res.content)
        detail = self.a.get(f"/api/support/tickets/{res.json()['id']}/").json()
        att = detail["messages"][0]["attachments"][0]
        self.assertEqual((att["name"], att["content_type"]), ("shot.png", "image/png"))
        got = self.a.get(f"/api/support/attachments/{att['id']}/")
        self.assertEqual((got.status_code, got["X-Content-Type-Options"]), (200, "nosniff"))
        self.assertEqual(self.b.get(f"/api/support/attachments/{att['id']}/").status_code, 404)

    def test_type_is_judged_by_content_and_limits_apply(self):
        self.assertEqual(self._open_with(self._file("x.png", b"MZ\x90\x00binary")).status_code, 400)  # an exe renamed .png
        self.assertEqual(self._open_with(self._file("log.txt", b"line1\nline2")).status_code, 201)
        four = [self._file(f"{i}.png", self.PNG) for i in range(4)]
        self.assertEqual(self._open_with(*four).status_code, 400)

    def test_reply_can_carry_a_file(self):
        tid = self._open().json()["id"]
        res = self.a.post(f"/api/support/tickets/{tid}/reply/", {"body": "more", "files": [self._file("a.pdf", b"%PDF-1.4 x")]}, format="multipart")
        self.assertEqual(res.status_code, 201, res.content)
        self.assertEqual(res.json()["messages"][-1]["attachments"][0]["content_type"], "application/pdf")


class ThrottleTests(TestCase):
    def test_reading_tickets_never_uses_up_the_write_allowance(self):
        from django.core.cache import cache

        cache.clear()
        user = get_user_model().objects.create_user(email="t@example.com", password="x-Pass-12345")
        client = APIClient()
        client.force_authenticate(user)
        statuses = {client.get("/api/support/tickets/").status_code for _ in range(30)}  # well past the old 5/hour
        self.assertEqual(statuses, {200})
