from datetime import UTC, datetime

import stripe
from django.conf import settings

from billing.providers.base import CheckoutSession, ProviderEvent


def _platform_currency() -> str:
    from branding.models import PlatformConfig

    platform = PlatformConfig.objects.first()
    return (getattr(platform, "currency_code", "") or "USD").lower()

_STRIPE_EVENT_MAP = {
    "checkout.session.completed": "checkout_completed",
    "invoice.paid": "invoice_paid",
    "invoice.payment_failed": "payment_failed",
    "customer.subscription.deleted": "subscription_deleted",
}


class StripeProvider:
    slug = "stripe"

    def __init__(self):
        stripe.api_key = settings.STRIPE_SECRET_KEY

    def create_checkout_session(self, subscription, success_url: str, cancel_url: str) -> CheckoutSession:
        # docs/dev/07-billing-state-machine.md: a pending plan change
        # (billing/views.py's SubscriptionChangePlanView, for a
        # subscription that isn't live-billed yet) is what this checkout
        # is actually for, if one is staged -- otherwise this is the
        # ordinary "pay for my current plan" checkout.
        #
        # Currency note: this checkout's real charge currency comes from
        # whichever currency the attached Stripe Price object
        # (plan.stripe_price_monthly_id/annual_id) was created in on
        # Stripe's side -- NOT from PlatformConfig.currency_code, which
        # only drives displayed prices and create_addon_invoice_item()
        # below. Changing currency_code alone does not change what a customer is
        # actually charged; an operator switching currencies must also
        # create matching Stripe Prices in the new currency and repoint
        # each Plan's stripe_price_*_id at them.
        plan = subscription.pending_plan or subscription.plan
        billing_period = subscription.pending_billing_period or subscription.billing_period
        session = stripe.checkout.Session.create(
            mode="subscription",
            line_items=[{"price": self._price_id_for_plan(subscription, plan=plan, billing_period=billing_period), "quantity": 1}],
            success_url=success_url,
            cancel_url=cancel_url,
            client_reference_id=str(subscription.id),
        )
        return CheckoutSession(checkout_url=session.url, provider_session_id=session.id)

    def verify_webhook(self, payload: bytes, headers: dict) -> ProviderEvent:
        sig_header = headers.get("Stripe-Signature", "")
        event = stripe.Webhook.construct_event(payload, sig_header, settings.STRIPE_WEBHOOK_SECRET)
        # This SDK version's event/nested objects are StripeObject
        # instances, not plain dicts -- .get() on them raises AttributeError
        # ("'get' is a dict method, but a Customer is not a dict"), it only
        # LOOKS dict-like via [] and attribute access. .to_dict() is what
        # actually makes .get() safe to use below.
        obj = event["data"]["object"].to_dict()
        # Since API version 2025-03-31 an invoice names its subscription under parent.subscription_details.
        details = (obj.get("parent") or {}).get("subscription_details") or {}
        provider_sub_id = obj.get("subscription") or details.get("subscription") or obj.get("id")
        ends = [((line.get("period") or {}).get("end") or 0) for line in (obj.get("lines") or {}).get("data") or []]
        # Stripe invoices carry amount_paid in cents already; checkout
        # sessions carry amount_total. Other event types (subscription
        # deleted) carry neither -- amount_cents defaults to 0 for those.
        amount_cents = obj.get("amount_paid") or obj.get("amount_total") or 0
        return ProviderEvent(
            event_id=event["id"],
            event_type=_STRIPE_EVENT_MAP.get(event["type"], event["type"]),
            provider_subscription_id=provider_sub_id,
            raw=event,
            amount_cents=amount_cents,
            client_reference_id=obj.get("client_reference_id") or "",
            provider_customer_id=obj.get("customer") or "",
            period_end=datetime.fromtimestamp(max(ends), UTC) if any(ends) else None,
        )

    def paid_until(self, subscription):
        found = stripe.Subscription.retrieve(subscription.provider_subscription_id).to_dict()
        ends = [found.get("current_period_end") or 0] + [item.get("current_period_end") or 0 for item in found["items"]["data"]]
        return datetime.fromtimestamp(max(ends), UTC) if any(ends) else None

    def create_invoice_checkout(self, invoice, success_url: str, cancel_url: str) -> CheckoutSession:
        session = stripe.checkout.Session.create(
            mode="payment",
            payment_method_types=["card"],  # paid at once: no payment that is confirmed days later
            customer_email=invoice.workspace.owner.email,
            line_items=[{"quantity": 1, "price_data": {
                "currency": invoice.currency.lower(), "unit_amount": invoice.amount_cents,
                "product_data": {"name": f"Invoice {invoice.number}: {invoice.title}"[:250]},
            }}],
            success_url=success_url,
            cancel_url=cancel_url,
            client_reference_id=f"invoice:{invoice.id}",
        )
        return CheckoutSession(checkout_url=session.url, provider_session_id=session.id)

    def cancel_subscription(self, provider_subscription_id: str) -> None:
        try:
            stripe.Subscription.cancel(provider_subscription_id)
        except stripe.InvalidRequestError as exc:
            if exc.code != "resource_missing":
                raise

    def _price_id_for_plan(self, subscription, plan=None, billing_period=None) -> str:
        plan = plan or subscription.plan
        billing_period = billing_period or subscription.billing_period
        price_id = plan.stripe_price_annual_id if billing_period == "annual" else plan.stripe_price_monthly_id
        if not price_id:
            raise ValueError(
                f"Stripe price is not configured for plan '{plan.name}' ({billing_period})."
            )
        return price_id

    def change_subscription_plan(self, subscription, new_plan, charge_now=False):
        """
        docs/user/03-deploying-a-project.md self-service "upgrade plan":
        swaps the live Stripe subscription's price and lets Stripe prorate
        the difference on the next invoice. Only meaningful once the
        subscription has a real provider_subscription_id -- a trialing
        subscription that hasn't been billed yet is switched by the caller
        without touching Stripe at all.
        """
        stripe_sub = stripe.Subscription.retrieve(subscription.provider_subscription_id)
        item_id = stripe_sub["items"]["data"][0]["id"]
        stripe.Subscription.modify(
            subscription.provider_subscription_id,
            items=[{"id": item_id, "price": self._price_id_for_plan(subscription, plan=new_plan)}],
            # charge_now: the difference is paid at once, and a refused card changes nothing. Used before a server is bought.
            **({"proration_behavior": "always_invoice", "payment_behavior": "error_if_incomplete"} if charge_now else {"proration_behavior": "create_prorations"}),
        )

    def create_addon_invoice_item(self, subscription, description: str, amount_cents: int):
        """
        One-off invoice line item for metered add-ons that aren't a plan
        swap -- extra staging/storage/RAM usage beyond the plan's included
        amount (billing/tasks.py's nightly overage billing). Attaches to
        the customer's next invoice rather than charging immediately.

        Currency was hardcoded "usd" regardless of PlatformConfig.currency_code
        -- meaning an operator billing in EUR (say) still got a real USD
        invoice item for every overage charge, silently mismatched against
        the currency their actual subscription price is in. Now reads the
        same admin-configured currency the pricing pages already display.
        """
        stripe.InvoiceItem.create(
            customer=subscription.provider_customer_id,
            subscription=subscription.provider_subscription_id,
            amount=amount_cents,
            currency=_platform_currency(),
            description=description,
        )

    def charge_addon_now(self, subscription, description: str, amount_cents: int):
        """
        billing/views.py's SubscriptionAddOnView: a real, immediate charge
        -- not attached to subscription.provider_subscription_id's next
        invoice like create_addon_invoice_item above, but its own
        standalone invoice created, finalized, and paid right now.
        Deliberately not attached to the subscription line-item flow: an
        add-on bought and reverted before the subscription's own next
        invoice would otherwise never actually get charged.
        """
        # Checkout keeps the card on the subscription, not on the customer, so a separate invoice has to name it.
        card = stripe.Subscription.retrieve(subscription.provider_subscription_id).to_dict().get("default_payment_method")
        invoice = stripe.Invoice.create(
            customer=subscription.provider_customer_id,
            collection_method="charge_automatically",
            auto_advance=False,
            currency=_platform_currency(),
            pending_invoice_items_behavior="exclude",
            **({"default_payment_method": card if isinstance(card, str) else card["id"]} if card else {}),
        )
        try:
            stripe.InvoiceItem.create(
                customer=subscription.provider_customer_id, invoice=invoice.id, amount=amount_cents, currency=_platform_currency(), description=description,
            )
            invoice = stripe.Invoice.finalize_invoice(invoice.id)
            if invoice.status != "paid":
                invoice = stripe.Invoice.pay(invoice.id)
            if invoice.status != "paid":
                raise RuntimeError(f"Payment for '{description}' did not succeed (invoice status: {invoice.status}).")
        except Exception:
            # The caller gives nothing when this fails, so nothing may be collected later either.
            if invoice.status == "draft":
                stripe.Invoice.delete(invoice.id)
            else:
                stripe.Invoice.void_invoice(invoice.id)
            raise
