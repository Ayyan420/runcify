from datetime import date, timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework.test import APIClient

from billing import custom_invoices as ci
from billing.models import CustomInvoice, CustomInvoiceLine
from projects.models import Project
from workspaces.models import Workspace


class CustomInvoiceTests(TestCase):
    def setUp(self):
        U = get_user_model()
        self.staff = U.objects.create_user("staff@example.com", "password12345", is_staff=True)
        self.owner = U.objects.create_user("owner@example.com", "password12345")
        self.other = U.objects.create_user("other@example.com", "password12345")
        self.ws = Workspace.objects.create(name="W", owner=self.owner)
        self.project = Project.objects.create(workspace=self.ws, name="shop")

    def make(self, **kw):
        inv = CustomInvoice.objects.create(workspace=self.ws, title="Odoo training", due_date=kw.pop("due_date", None), project=kw.pop("project", None))
        CustomInvoiceLine.objects.create(invoice=inv, description="Day of training", quantity=2, unit_price="150.50")
        CustomInvoiceLine.objects.create(invoice=inv, description="Setup", quantity=1, unit_price="99.99")
        with patch("billing.custom_invoices._email") as mail:
            ci.issue_if_new(inv, self.staff)
        inv.refresh_from_db()
        return inv, mail

    def test_total_number_and_email(self):
        inv, mail = self.make()
        self.assertEqual(inv.amount_cents, 40099)
        self.assertTrue(inv.number.startswith("CINV-"))
        self.assertEqual(inv.issued_by, self.staff)
        self.assertTrue(mail.called)
        self.assertIsNotNone(inv.sent_at)

    def test_numbers_are_unique(self):
        a, _ = self.make()
        b, _ = self.make()
        self.assertNotEqual(a.number, b.number)

    def test_empty_invoice_is_refused(self):
        inv = CustomInvoice.objects.create(workspace=self.ws, title="Nothing")
        with self.assertRaises(ValueError):
            ci.finalize(inv)

    def test_paid_then_cannot_be_voided_or_paid_twice(self):
        inv, _ = self.make()
        with patch("billing.custom_invoices._email"):
            self.assertTrue(ci.mark_paid(inv, self.staff))
            self.assertFalse(ci.mark_paid(inv, self.staff))
        self.assertFalse(ci.void(inv))
        inv.refresh_from_db()
        self.assertEqual(inv.status, "paid")
        self.assertIsNotNone(inv.paid_at)

    def test_reminders_once_each(self):
        inv, _ = self.make(due_date=date.today() + timedelta(days=2))
        with patch("billing.custom_invoices._email") as mail:
            self.assertEqual(ci.send_reminders(), 1)
            self.assertEqual(ci.send_reminders(), 0)
            self.assertEqual(ci.send_reminders(date.today() + timedelta(days=3)), 1)   # 1 day overdue
            self.assertEqual(ci.send_reminders(date.today() + timedelta(days=3)), 0)
            self.assertEqual(ci.send_reminders(date.today() + timedelta(days=9)), 1)   # 7 days overdue
        self.assertEqual(mail.call_count, 3)

    def test_paid_invoices_get_no_reminders(self):
        inv, _ = self.make(due_date=date.today() - timedelta(days=5))
        with patch("billing.custom_invoices._email"):
            ci.mark_paid(inv)
            self.assertEqual(ci.send_reminders(), 0)

    def test_customer_sees_only_their_own_and_pdfs(self):
        inv, _ = self.make(project=self.project)
        mine, theirs = APIClient(), APIClient()
        mine.force_authenticate(self.owner)
        theirs.force_authenticate(self.other)
        rows = mine.get("/api/billing/custom-invoices/").json()["results"]
        self.assertEqual([r["number"] for r in rows], [inv.number])
        self.assertEqual(theirs.get("/api/billing/custom-invoices/").json()["results"], [])
        r = mine.get(f"/api/billing/custom-invoices/{inv.id}/pdf/")
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.content.startswith(b"%PDF"))
        self.assertEqual(theirs.get(f"/api/billing/custom-invoices/{inv.id}/pdf/").status_code, 404)
        self.assertEqual(mine.get(f"/api/billing/custom-invoices/{inv.id}/receipt/").status_code, 409)
        with patch("billing.custom_invoices._email"):
            ci.mark_paid(inv)
        self.assertEqual(mine.get(f"/api/billing/custom-invoices/{inv.id}/receipt/").status_code, 200)
        self.assertEqual(theirs.get(f"/api/billing/custom-invoices/{inv.id}/receipt/").status_code, 404)

    def test_void_hides_it_from_the_customer(self):
        inv, _ = self.make()
        ci.void(inv)
        c = APIClient(); c.force_authenticate(self.owner)
        self.assertEqual(c.get("/api/billing/custom-invoices/").json()["results"], [])

    def test_not_deletable_in_admin(self):
        from django.contrib import admin
        self.assertFalse(admin.site._registry[CustomInvoice].has_delete_permission(None))

    def test_html_in_text_cannot_break_the_pdf(self):
        inv = CustomInvoice.objects.create(workspace=self.ws, title="<b>x</b> & <script>")
        CustomInvoiceLine.objects.create(invoice=inv, description="<i>bad & ugly</i>", quantity=1, unit_price="5")
        with patch("billing.custom_invoices._email"):
            ci.issue_if_new(inv, self.staff)
        from billing import pdf
        self.assertTrue(pdf.custom_invoice_pdf(inv).startswith(b"%PDF"))


class AttachmentTests(TestCase):
    def test_invoice_and_receipt_emails_carry_the_pdf(self):
        U = get_user_model()
        owner = U.objects.create_user("o2@example.com", "password12345")
        ws = Workspace.objects.create(name="W2", owner=owner)
        inv = CustomInvoice.objects.create(workspace=ws, title="Training")
        CustomInvoiceLine.objects.create(invoice=inv, description="Day", quantity=1, unit_price="10")
        with patch("billing.custom_invoices._email") as mail:
            ci.issue_if_new(inv, None)
        self.assertEqual(mail.call_args.kwargs.get("pdf"), "invoice")
        inv.refresh_from_db()
        with patch("branding.email_delivery.send_platform_email") as send:
            ci.mark_paid(inv)
        name, data, mime = send.call_args.args[3][0]
        self.assertTrue(name.startswith("RCT-") and name.endswith(".pdf"))
        self.assertTrue(data.startswith(b"%PDF"))
        self.assertEqual(mime, "application/pdf")
