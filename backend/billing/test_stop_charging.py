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
        cancel.assert_called_once_with("sub_9")  # the one it replaces
        self.sub.refresh_from_db()
        self.assertEqual((self.sub.status, self.sub.provider_subscription_id), ("active", "sub_new"))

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
