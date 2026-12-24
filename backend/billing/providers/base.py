"""
docs/dev/14-payment-providers.md: same adapter pattern as
deployment_engine/adapter.py -- Stripe is the first implementation, a
second processor (PayPal, a regional gateway, etc.) implements the same
Protocol later without touching the billing state machine
(billing/tasks.py, billing/webhooks.py's status-transition logic).
"""

from dataclasses import dataclass
from datetime import datetime
from typing import Protocol


@dataclass
class CheckoutSession:
    checkout_url: str
    provider_session_id: str


@dataclass
class ProviderEvent:
    """Normalized shape every provider's webhook payload gets mapped to."""

    event_id: str
    event_type: str  # one of: checkout_completed, invoice_paid, payment_failed, subscription_deleted
    provider_subscription_id: str
    raw: dict
    amount_cents: int = 0  # 0 when the event type carries no amount (e.g. subscription_deleted)
    # Only ever populated on checkout_completed: the local Subscription.id
    # the checkout session was created for (billing/views.py sets this as
    # Stripe's client_reference_id) and the provider's customer id. The
    # very first checkout for a subscription is the one time
    # provider_subscription_id can't be used to find it locally -- it's
    # empty until this event backfills it (billing/webhooks.py).
    client_reference_id: str = ""
    provider_customer_id: str = ""
    period_end: datetime | None = None  # invoice_paid: until when the subscription is paid


class PaymentProvider(Protocol):
    slug: str

    def create_checkout_session(self, subscription, success_url: str, cancel_url: str) -> CheckoutSession: ...

    def verify_webhook(self, payload: bytes, headers: dict) -> ProviderEvent: ...

    def paid_until(self, subscription) -> datetime | None: ...

    def create_invoice_checkout(self, invoice, success_url: str, cancel_url: str) -> CheckoutSession:
        """One card payment for an invoice written by staff. Its message comes back with client_reference_id "invoice:<id>"."""
        ...

    def cancel_subscription(self, provider_subscription_id: str) -> None:
        """Ends it now, so it is never charged again. One that is already gone counts as ended."""
        ...

    def change_subscription_plan(self, subscription, new_plan) -> None: ...

    def create_addon_invoice_item(self, subscription, description: str, amount_cents: int) -> None: ...

    def charge_addon_now(self, subscription, description: str, amount_cents: int) -> None:
        """
        Unlike create_addon_invoice_item (which attaches a line item to
        whatever invoice Stripe generates next -- the nightly overage
        billing use case), this charges immediately: a customer
        increasing extra RAM/storage right now must actually pay right
        now, not have it merely queued for the next invoice, which a
        buy-then-immediately-downgrade-back could dodge entirely. Must
        raise if the charge doesn't succeed -- callers apply the resource
        increase only after this returns without error.
        """
        ...
