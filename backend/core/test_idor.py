"""Every endpoint added in this round must refuse someone who should not reach it."""

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from rest_framework.test import APIClient

from billing.models import ManualPayment, ManualPaymentMethod
from billing.tests import _ProjectFixtureTestCase
from projects.models import ProjectMember
from support.models import Ticket, TicketAttachment, TicketMessage

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 32


@override_settings(PRIVATE_MEDIA_ROOT="/tmp/runcify-idor-test")
class StrangerCannotReachTests(_ProjectFixtureTestCase):
    def setUp(self):
        super().setUp()
        User = get_user_model()
        self.owner = self.project.workspace.owner
        self.stranger = User.objects.create_user(email="stranger@example.com", password="x-Pass-12345")
        self.tester = User.objects.create_user(email="tester@example.com", password="x-Pass-12345")
        ProjectMember.objects.create(project=self.project, user=self.tester, role="tester")
        self.env = self.project.environments.get(kind="staging")
        self.sub = self.project.subscription
        method = ManualPaymentMethod.objects.create(title="Bank", instructions="x")
        self.payment = ManualPayment.objects.create(
            subscription=self.sub, method=method, submitted_by=self.owner, months=1, amount_cents=100, reference="r",
            receipt=SimpleUploadedFile("r.png", PNG),
        )
        self.ticket = Ticket.objects.create(user=self.owner, subject="s")
        msg = TicketMessage.objects.create(ticket=self.ticket, author=self.owner, body="b")
        self.attachment = TicketAttachment.objects.create(message=msg, file=SimpleUploadedFile("a.png", PNG), name="a.png", size=len(PNG), content_type="image/png")

    def _client(self, user):
        c = APIClient()
        c.force_authenticate(user)
        return c

    def _routes(self):
        e, p = self.env.id, self.project.id
        return [
            ("post", f"/api/environments/{e}/sleep/"), ("post", f"/api/environments/{e}/wake/"),
            ("get", f"/api/environments/{e}/build-log/"), ("get", f"/api/environments/{e}/uptime/"),
            ("get", f"/api/environments/{e}/alert-rules/"), ("post", f"/api/environments/{e}/alert-rules/"),
            ("post", f"/api/projects/{p}/clone/"), ("post", f"/api/projects/{p}/delete-request/"),
            ("delete", f"/api/projects/{p}/"), ("post", f"/api/projects/{p}/leave/"),
            ("get", f"/api/billing/manual/payments/{self.payment.id}/receipt/"),
            ("get", f"/api/billing/subscriptions/{self.sub.id}/manual-quote/"), ("post", f"/api/billing/subscriptions/{self.sub.id}/manual-payment/"),
            ("post", f"/api/billing/manual/payments/{self.payment.id}/cancel/"), ("post", f"/api/support/tickets/{self.ticket.id}/close/"),
            ("get", f"/api/support/tickets/{self.ticket.id}/"), ("post", f"/api/support/tickets/{self.ticket.id}/reply/"),
            ("get", f"/api/support/attachments/{self.attachment.id}/"),
        ]

    def test_every_route_listed_here_really_exists(self):
        """A mistyped URL would 404 for everyone and make the checks below pass for the wrong reason."""
        from django.urls import resolve

        for _method, url in self._routes():
            resolve(url)

    def test_a_stranger_gets_nothing(self):
        client = self._client(self.stranger)
        for method, url in self._routes():
            res = getattr(client, method)(url, {}, format="json") if method != "get" else client.get(url)
            self.assertIn(res.status_code, (403, 404), f"{method.upper()} {url} -> {res.status_code}")

    def test_a_tester_can_look_but_not_change_or_remove_anything(self):
        client = self._client(self.tester)
        for method, url in [("post", f"/api/environments/{self.env.id}/sleep/"), ("post", f"/api/environments/{self.env.id}/wake/"),
                            ("post", f"/api/environments/{self.env.id}/alert-rules/"), ("post", f"/api/projects/{self.project.id}/clone/"),
                            ("post", f"/api/projects/{self.project.id}/delete-request/"), ("delete", f"/api/projects/{self.project.id}/")]:
            res = getattr(client, method)(url, {"metric": "cpu", "threshold": 50, "name": "x"}, format="json")
            self.assertIn(res.status_code, (403, 404), f"{method.upper()} {url} -> {res.status_code}")
        self.assertEqual(client.get(f"/api/environments/{self.env.id}/uptime/").status_code, 200)  # reading is fine

    def test_staff_only_views_refuse_ordinary_users_and_anonymous_visitors(self):
        for url in ("/admin/billing/manualpayment/", f"/admin/billing/manualpayment/{self.payment.id}/receipt/"):
            self.assertIn(APIClient().get(url).status_code, (301, 302, 403))
            c = APIClient()
            c.force_login(self.owner)
            self.assertIn(c.get(url).status_code, (301, 302, 403, 404))

    def test_anonymous_visitors_cannot_use_any_of_them(self):
        client = APIClient()
        for method, url in self._routes():
            res = getattr(client, method)(url, {}, format="json") if method != "get" else client.get(url)
            self.assertIn(res.status_code, (401, 403), f"{method.upper()} {url} -> {res.status_code}")
