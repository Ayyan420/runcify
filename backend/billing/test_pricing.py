"""The price a customer is shown is the price they pay, for every way of paying."""
from datetime import UTC, datetime
from unittest import mock

from django.core.cache import cache

from billing import pricing
from billing.manual import quote_cents
from billing.models import PlanRegionPrice, PricingRule
from billing.tasks import _bill_extra_usage
from core.test_eusol_gaps import Base
from infrastructure.models import DeploymentRegion


class PricingTests(Base):
    def setUp(self):
        super().setUp()
        self.sub = self.project.subscription
        self.region, _ = DeploymentRegion.objects.update_or_create(code=self.server.region, defaults={"label": "Here", "monthly_adjustment_cents": 200})
        PricingRule.objects.filter(resource_type="staging_environment").delete()
        PricingRule.objects.create(resource_type="staging_environment", stack="", unit_price_monthly_cents=500, unit_price_annual_cents=5000)
        self.sub.plan, self.sub.extra_staging_count, self.sub.billing_period = self.make_plan(), 1, "monthly"
        self.sub.status, self.sub.provider_subscription_id = "active", "sub_1"
        self.sub.save()

    def test_plan_add_ons_and_region_make_the_total(self):
        self.assertEqual(pricing.total_cents(self.sub), 1000 + 500 + 200)
        self.assertEqual(pricing.total_cents(self.sub, annual=True), 10000 + 5000 + 2400)

    def test_a_bank_transfer_pays_the_same_total(self):
        self.assertEqual(quote_cents(self.sub, 3), 3 * 1700)
        self.assertEqual(quote_cents(self.sub, 12), 17400)

    def test_a_plan_can_have_its_own_price_in_a_region(self):
        PlanRegionPrice.objects.create(plan=self.sub.plan, region=self.region, price_monthly_cents=800, price_annual_cents=8000)
        self.assertEqual(pricing.total_cents(self.sub), 800 + 500)

    def test_a_free_plan_has_no_surcharge(self):
        self.sub.plan = self.make_plan(price_monthly_cents=0, price_annual_cents=0)
        self.assertEqual(pricing.region_cents(self.sub.plan, self.region.code), 0)

    def test_the_card_customer_gets_extras_and_region_on_the_invoice_every_period(self):
        with mock.patch("billing.tasks.get_provider") as provider:
            item = provider.return_value.create_addon_invoice_item
            self.sub.billing_period = "annual"
            self.sub.save()
            for end in (datetime(2027, 1, 1, tzinfo=UTC), datetime(2028, 1, 1, tzinfo=UTC)):
                self.sub.refresh_from_db()
                self.sub.current_period_end = end
                self.sub.save()
                _bill_extra_usage()
                _bill_extra_usage()
        self.assertEqual([c.kwargs["amount_cents"] for c in item.call_args_list], [7400, 7400])


class StripeBase(Base):
    def send(self, kind, obj, event_id="evt"):
        fake = {"id": event_id, "type": kind, "data": {"object": mock.Mock(to_dict=lambda: obj)}}
        with mock.patch("stripe.Webhook.construct_event", return_value=fake):
            return self.client.post("/api/webhooks/stripe/", b"{}", content_type="application/json", HTTP_STRIPE_SIGNATURE="x")

    def setUp(self):
        super().setUp()
        self.sub = self.project.subscription
        self.sub.status, self.sub.provider_subscription_id, self.sub.payment_provider = "past_due", "sub_9", "stripe"
        self.sub.save()

    def invoice(self, end, **kw):
        return {"id": "in_1", "amount_paid": 1000, "parent": {"subscription_details": {"subscription": "sub_9"}}, "lines": {"data": [{"period": {"end": 5}}, {"period": {"end": end}}]}, **kw}


class StripeMessageTests(StripeBase):
    def test_a_renewal_in_stripes_current_format_is_recorded_with_its_period(self):
        self.send("invoice.paid", self.invoice(1830000000))
        self.sub.refresh_from_db()
        self.assertEqual((self.sub.status, self.sub.current_period_end), ("active", datetime.fromtimestamp(1830000000, UTC)))
        self.send("invoice.paid", self.invoice(1820000000), "evt2")  # an older message arriving late
        self.sub.refresh_from_db()
        self.assertEqual(self.sub.current_period_end, datetime.fromtimestamp(1830000000, UTC))

    def test_a_failed_card_in_the_current_format_is_noticed(self):
        self.sub.status = "active"
        self.sub.save()
        self.send("invoice.payment_failed", self.invoice(0))
        self.sub.refresh_from_db()
        self.assertEqual(self.sub.status, "past_due")

    def test_the_older_format_still_works(self):
        self.send("invoice.paid", self.invoice(1830000000, parent=None, subscription="sub_9"))
        self.sub.refresh_from_db()
        self.assertEqual(self.sub.status, "active")

    def test_the_first_payment_sets_the_period_whatever_arrives_first(self):
        self.sub.provider_subscription_id = ""
        self.sub.save()
        until = datetime(2027, 5, 1, tzinfo=UTC)
        with mock.patch("billing.providers.stripe_provider.StripeProvider.paid_until", return_value=until):
            self.send("checkout.session.completed", {"id": "cs", "subscription": "sub_new", "client_reference_id": str(self.sub.id)})
        self.sub.refresh_from_db()
        self.assertEqual((self.sub.status, self.sub.current_period_end), ("active", until))

    def test_a_refused_card_leaves_no_invoice_to_be_collected_later(self):
        from billing.providers.stripe_provider import StripeProvider

        with mock.patch("billing.providers.stripe_provider.stripe") as api:
            api.Subscription.retrieve.return_value.to_dict.return_value = {"default_payment_method": "pm_1"}
            api.Invoice.finalize_invoice.return_value = mock.Mock(id="in_5", status="open")
            api.Invoice.pay.side_effect = RuntimeError("card declined")
            with self.assertRaises(RuntimeError):
                StripeProvider().charge_addon_now(self.sub, "RAM", 500)
            api.Invoice.void_invoice.assert_called_once_with("in_5")
            self.assertEqual(api.Invoice.create.call_args.kwargs["default_payment_method"], "pm_1")


class StaffPlanTests(Base):
    def test_only_staff_see_and_use_it(self):
        plan = self.make_plan(name="Private deal", staff_only=True)
        names = lambda api: [p["name"] for p in (lambda d: d["results"] if isinstance(d, dict) else d)(api.get("/api/billing/plans/").json())]  # noqa: E731
        self.assertNotIn("Private deal", names(self.api))
        self.assertNotIn("Private deal", names(self.client))
        self.assertIn("Private deal", names(self.boss))
        res = self.api.post("/api/projects/", self.payload(plan_id=str(plan.id)), format="json")
        self.assertEqual((res.status_code, "plan_id" in res.json()), (400, True))
        self.assertEqual(self.api.patch(f"/api/billing/subscriptions/{self.project.subscription.id}/change-plan/", {"plan_id": str(plan.id)}, format="json").status_code, 404)


class ConfirmEmailTests(Base):
    def setUp(self):
        super().setUp()
        cache.clear()
        from branding.models import EmailConfig

        self.owner.email_verified_at = None
        self.owner.save()
        self.mail = EmailConfig.objects.create(enabled=True, provider="custom_smtp", host="mail.test")

    def create(self, api=None):
        with mock.patch("environments.tasks.run_deployment"):
            return (api or self.api).post("/api/projects/", self.payload(), format="json")

    def test_no_project_before_the_address_is_confirmed(self):
        res = self.create()
        self.assertEqual(res.status_code, 400)
        self.assertIn("email", res.json())
        self.assertTrue(self.api.get("/api/auth/me/").json()["must_confirm_email"])
        with mock.patch("accounts.emailverify.send_platform_email", return_value=True) as send:
            self.assertEqual(self.api.post("/api/auth/verify-email/resend/").json(), {"sent": True})
        token = send.call_args.args[2].split("verify=")[1].split()[0]
        self.assertEqual(self.client.post("/api/auth/verify-email/", {"token": token}).status_code, 200)
        self.owner.refresh_from_db()
        self.assertEqual(self.create().status_code, 201)

    def test_a_copy_of_a_project_needs_it_too(self):
        self.github()
        res = self.api.post(f"/api/projects/{self.project.id}/clone/", {}, format="json")
        self.assertEqual((res.status_code, "email" in res.json()), (400, True), res.content)

    def test_nobody_is_locked_out_when_no_e_mail_can_be_sent_or_the_rule_is_off(self):
        from branding.models import PlatformConfig

        self.mail.enabled = False
        self.mail.save()
        self.assertFalse(self.api.get("/api/auth/me/").json()["must_confirm_email"])
        self.mail.enabled = True
        self.mail.save()
        PlatformConfig.objects.update_or_create(defaults={"require_verified_email": False})
        self.assertFalse(self.api.get("/api/auth/me/").json()["must_confirm_email"])

    def test_signing_up_works_while_the_mail_server_is_down(self):
        with mock.patch("accounts.emailverify.send_platform_email", side_effect=RuntimeError("down")):
            res = self.client.post("/api/auth/signup/", {"email": "new@x.test", "password": "Good-pass-77!"})
        self.assertEqual(res.status_code, 201)
