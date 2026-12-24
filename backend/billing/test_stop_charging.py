"""Nobody is charged for something they no longer have, and no payment message is lost."""
from datetime import timedelta
from unittest import mock

from django.utils import timezone

from billing.models import Invoice, ProcessedWebhookEvent
from billing.tasks import nightly_reconciliation, stop_charging
from billing.test_pricing import StripeBase

CANCEL = "stripe.Subscription.cancel"


class StopChargingTests(StripeBase):
    def setUp(self):
        super().setUp()
        queue = mock.patch("billing.tasks.stop_charging.delay", side_effect=lambda *a: stop_charging(*a))  # at once, not through the real queue
        queue.start()
        self.addCleanup(queue.stop)

    def test_deleting_a_project_ends_its_card_subscription(self):
        from projects.views import delete_project

        with mock.patch(CANCEL) as cancel, self.captureOnCommitCallbacks(execute=True):
            delete_project(self.project, self.owner)
        cancel.assert_called_once_with("sub_9")

    def test_one_that_could_not_be_ended_is_tried_every_night_and_staff_are_told(self):
        self.project.deleted_at = timezone.now() - timedelta(days=30)  # also one deleted before this rule existed
        self.project.save()
        with mock.patch(CANCEL, side_effect=RuntimeError("down")), mock.patch("billing.tasks.send_platform_email") as mail:
            nightly_reconciliation()
        self.assertTrue(any(c.args[0] == self.staff.email and "sub_9" in c.args[2] for c in mail.call_args_list))
        with mock.patch(CANCEL) as cancel:
            nightly_reconciliation()
            nightly_reconciliation()
        cancel.assert_called_once_with("sub_9")
        self.sub.refresh_from_db()
        self.assertEqual(self.sub.status, "cancelled")

    def test_one_that_is_already_gone_counts_as_ended(self):
        import stripe

        with mock.patch(CANCEL, side_effect=stripe.InvalidRequestError("No such subscription", "id", code="resource_missing")):
            self.assertTrue(stop_charging("stripe", "sub_9"))
        with mock.patch(CANCEL, side_effect=stripe.InvalidRequestError("No", "id", code="other")):
            self.assertFalse(stop_charging("stripe", "sub_9"))

    def test_when_the_subscription_ends_the_apps_stop_and_paying_again_starts_them(self):
        self.project.environments.update(status="running")
        with mock.patch("billing.tasks.get_engine") as engine, self.captureOnCommitCallbacks(execute=True):
            self.send("customer.subscription.deleted", {"id": "sub_9"})
        self.assertEqual(engine.return_value.stop.call_count, self.project.environments.count())
        self.assertEqual(set(self.project.environments.values_list("status", flat=True)), {"stopped"})
        with mock.patch("billing.tasks.redeploy_project_environments") as start, mock.patch(CANCEL) as cancel, \
                mock.patch("billing.providers.stripe_provider.StripeProvider.paid_until", return_value=None), self.captureOnCommitCallbacks(execute=True):
            self.send("checkout.session.completed", {"id": "cs", "subscription": "sub_new", "client_reference_id": str(self.sub.id)}, "evt2")
        start.assert_called_once()
        cancel.assert_not_called()  # the old one is gone already
        self.sub.refresh_from_db()
        self.assertEqual((self.sub.status, self.sub.provider_subscription_id), ("active", "sub_new"))

    def test_a_new_card_subscription_replaces_the_old_one(self):
        with mock.patch(CANCEL) as cancel:
            self.checkout()
        cancel.assert_called_once_with("sub_9")

    def test_a_message_that_could_not_be_applied_is_applied_when_it_is_sent_again(self):
        with mock.patch("billing.webhooks.Invoice.objects.create", side_effect=RuntimeError("database went away")):
            self.assertEqual(self.send("invoice.paid", self.invoice(1830000000)).status_code, 500)
        self.sub.refresh_from_db()
        self.assertEqual((ProcessedWebhookEvent.objects.count(), self.sub.status), (0, "past_due"))
        self.assertEqual(self.send("invoice.paid", self.invoice(1830000000)).status_code, 200)
        self.assertTrue(self.send("invoice.paid", self.invoice(1830000000)).json()["already_processed"])
        self.assertEqual(Invoice.objects.filter(subscription=self.sub).count(), 1)

    def test_a_second_checkout_is_refused_while_the_card_is_being_charged(self):
        self.sub.status = "active"
        self.sub.save()
        self.assertEqual(self.api.post(f"/api/billing/subscriptions/{self.sub.id}/checkout/").status_code, 409)

    def test_a_customer_on_a_private_plan_can_change_how_they_pay_for_it(self):
        plan = self.make_plan(name="Private deal", staff_only=True, is_active=False)
        self.sub.plan, self.sub.status, self.sub.provider_subscription_id = plan, "trialing", ""
        self.sub.save()
        res = self.api.patch(f"/api/billing/subscriptions/{self.sub.id}/change-plan/", {"plan_id": str(plan.id), "billing_period": "annual"}, format="json")
        self.assertNotEqual(res.status_code, 404, res.content)

    def checkout(self, event_id="evt", **kw):
        with mock.patch("billing.providers.stripe_provider.StripeProvider.paid_until", return_value=None), self.captureOnCommitCallbacks(execute=True):
            return self.send("checkout.session.completed", {"id": "cs", "subscription": "sub_new", "client_reference_id": str(self.sub.id), **kw}, event_id)

    def test_somebody_who_paid_by_bank_transfer_can_change_to_card(self):
        self.sub.payment_provider, self.sub.provider_subscription_id, self.sub.current_period_end = "manual", "", timezone.now() - timedelta(days=1)
        self.sub.save()
        with mock.patch("stripe.checkout.Session.create", return_value=mock.Mock(url="https://pay", id="cs")), mock.patch("billing.providers.stripe_provider.StripeProvider._price_id_for_plan", return_value="price_1"):
            self.assertEqual(self.api.post(f"/api/billing/subscriptions/{self.sub.id}/checkout/").json().get("checkout_url"), "https://pay")
        self.checkout()
        nightly_reconciliation()  # must not take it for a bank transfer that ran out
        self.sub.refresh_from_db()
        self.assertEqual((self.sub.status, self.sub.payment_provider, self.sub.provider_subscription_id), ("active", "stripe", "sub_new"))

    def test_after_a_card_subscription_ended_a_bank_transfer_is_possible(self):
        from billing.manual import can_pay_manually

        self.assertFalse(can_pay_manually(self.sub))
        with mock.patch("billing.tasks.get_engine"), self.captureOnCommitCallbacks(execute=True):
            self.send("customer.subscription.deleted", {"id": "sub_9"})
        self.sub.refresh_from_db()
        self.assertTrue(can_pay_manually(self.sub))

    def test_paying_for_a_project_that_was_deleted_meanwhile_is_not_charged_every_month(self):
        self.project.deleted_at = timezone.now()
        self.project.save()
        with mock.patch(CANCEL) as cancel, mock.patch("branding.alerts.alert_operator") as alert:
            self.checkout()
        cancel.assert_called_once_with("sub_new")
        self.assertIn("Refund", alert.call_args.args[1])

    def test_an_invoice_written_by_staff_is_paid_by_card_once(self):
        from billing.models import CustomInvoice

        inv = CustomInvoice.objects.create(workspace=self.ws, title="Training", amount_cents=5000)
        url = f"/api/billing/custom-invoices/{inv.id}/pay/"
        with self.settings(STRIPE_SECRET_KEY=""):
            self.assertEqual(self.api.post(url).status_code, 503)
        with self.settings(STRIPE_SECRET_KEY="sk_test"), mock.patch("stripe.checkout.Session.create", return_value=mock.Mock(url="https://pay", id="cs")) as create:
            self.assertEqual(self.api.post(url).json(), {"checkout_url": "https://pay"})
            self.assertEqual(self.boss.post(url).status_code, 404)  # not their invoice
        self.assertEqual((create.call_args.kwargs["mode"], create.call_args.kwargs["line_items"][0]["price_data"]["unit_amount"]), ("payment", 5000))
        inv.refresh_from_db()
        self.assertEqual(inv.status, "pending")  # opening the page is not paying
        paid = {"subscription": None, "client_reference_id": create.call_args.kwargs["client_reference_id"]}
        with mock.patch("branding.alerts.alert_operator") as alert:
            self.checkout(**paid)
            inv.refresh_from_db()
            self.assertEqual(inv.status, "paid")
            self.checkout("evt2", **paid)
        self.assertEqual(["refund" in c.args[0] for c in alert.call_args_list], [False, True])
        self.assertEqual(self.api.post(url).status_code, 409)
        self.sub.refresh_from_db()
        self.assertEqual(self.sub.status, "past_due")  # the project's own subscription is not touched
