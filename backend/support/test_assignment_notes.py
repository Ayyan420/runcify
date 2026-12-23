from django.contrib.auth import get_user_model
from unittest.mock import patch
from django.test import TestCase
from rest_framework.test import APIClient

from support.models import Ticket, TicketMessage

User = get_user_model()


class AssignmentAndInternalNoteTests(TestCase):
    def setUp(self):
        self.customer = User.objects.create_user("cust@example.com", "password12345")
        self.staff = User.objects.create_user("s1@example.com", "password12345", is_staff=True, is_superuser=True)
        self.staff2 = User.objects.create_user("s2@example.com", "password12345", is_staff=True, is_superuser=True)
        self.c, self.s = APIClient(), APIClient()
        self.c.force_authenticate(self.customer)
        self.s.force_authenticate(self.staff)
        self.ticket = Ticket.objects.create(user=self.customer, subject="Help")
        TicketMessage.objects.create(ticket=self.ticket, author=self.customer, body="visible question")

    def test_internal_note_is_hidden_from_customer_and_not_emailed(self):
        with patch("branding.email_delivery.send_platform_email") as send:
            r = self.s.post(f"/api/operator/tickets/{self.ticket.id}/reply/", {"body": "secret: looks like their fault", "internal": True}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        send.assert_not_called()
        self.ticket.refresh_from_db()
        self.assertEqual(self.ticket.status, "open")
        detail = self.c.get(f"/api/support/tickets/{self.ticket.id}/").json()
        self.assertEqual([m["body"] for m in detail["messages"]], ["visible question"])
        self.assertNotIn("secret", str(self.c.get("/api/support/tickets/").json()))
        self.assertEqual(self.c.get("/api/support/tickets/").json()["results"][0]["message_count"], 1)
        staff_view = self.s.get(f"/api/operator/tickets/{self.ticket.id}/").json()
        self.assertTrue(any(m["internal"] for m in staff_view["messages"]))

    def test_normal_reply_still_reaches_customer(self):
        self.s.post(f"/api/operator/tickets/{self.ticket.id}/reply/", {"body": "Fixed."}, format="json")
        bodies = [m["body"] for m in self.c.get(f"/api/support/tickets/{self.ticket.id}/").json()["messages"]]
        self.assertIn("Fixed.", bodies)

    def test_assign_me_other_unassign_and_customer_cannot_see_it(self):
        url = f"/api/operator/tickets/{self.ticket.id}/assign/"
        self.assertEqual(self.s.post(url, {"assigned_to": "me"}, format="json").json()["assigned_to"], "s1@example.com")
        self.assertEqual(self.s.post(url, {"assigned_to": "S2@example.com"}, format="json").json()["assigned_to"], "s2@example.com")
        self.assertEqual(self.s.post(url, {"assigned_to": "cust@example.com"}, format="json").status_code, 400)
        self.assertEqual(self.s.get("/api/operator/tickets/").json()["results"][0]["assigned_to"], "s2@example.com")
        self.assertNotIn("assigned", str(self.c.get(f"/api/support/tickets/{self.ticket.id}/").json()))
        self.assertEqual(self.s.post(url, {"assigned_to": ""}, format="json").json()["assigned_to"], "")

    def test_customer_cannot_use_operator_endpoints(self):
        self.assertIn(self.c.post(f"/api/operator/tickets/{self.ticket.id}/assign/", {"assigned_to": "me"}, format="json").status_code, (401, 403))
