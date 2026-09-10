# Payment Providers

Same shape as the deployment engine adapter (`dev/05-deployment-engine-
adapter.md`): one `PaymentProvider` interface, Stripe is the first (and
for now only) real implementation, and the billing state machine
(`dev/07-billing-state-machine.md`) never talks to Stripe's SDK directly —
it only sees a normalized `ProviderEvent`.

## The interface

```python
class PaymentProvider(Protocol):
    slug: str
    def create_checkout_session(self, subscription, success_url, cancel_url) -> CheckoutSession: ...
    def verify_webhook(self, payload: bytes, headers: dict) -> ProviderEvent: ...
```

`ProviderEvent` normalizes every provider's webhook payload down to five
fields: `event_id`, `event_type` (one of `checkout_completed`,
`invoice_paid`, `payment_failed`, `subscription_deleted`),
`provider_subscription_id`, `amount_cents` (0 for event types that carry
no amount), and the raw payload for debugging. The state-transition logic
in `billing/webhooks.py` (`PaymentWebhookView`) only ever looks at these
fields — it has no idea whether the event came from Stripe or anything else.

## Billing history (`Invoice`)

`invoice_paid` and `payment_failed` events also create an `Invoice` row
(`subscription`, `amount_cents`, `status`, `provider_invoice_id`) — this is
what powers the customer-visible `GET /billing/invoices/` (Settings page's
"Billing history"). Invoices are populated by the webhook handler only;
nothing else writes them, so a customer's billing history is always
exactly what the payment provider actually reported, not something the
app can drift out of sync with by computing it independently.

## Adding a second provider later

1. Implement the `PaymentProvider` protocol in
   `billing/providers/<name>_provider.py`, mapping that provider's own
   webhook event names into the same four `event_type` values.
2. Register it in `billing/providers/registry.py`'s `_PROVIDERS` dict.
3. It's immediately reachable at `POST /api/webhooks/<slug>/` — the URL
   route (`runcify/urls.py`) is already generic, dispatched by the
   `provider` slug in the path.
4. New subscriptions can set `Subscription.payment_provider = "<slug>"`;
   existing Stripe subscriptions are untouched.

No changes needed to `billing/tasks.py`'s nightly reconciliation or the
`Subscription.status` state machine — those only ever read `status`,
which every provider's webhook handler sets the same way.

## What's real vs. stubbed right now

- `StripeProvider.verify_webhook()` is real (uses `stripe.Webhook.construct_event`).
- `StripeProvider.create_checkout_session()` is scaffolded but needs a
  real Stripe Price ID per Plan wired up — see `_price_id_for_plan()`'s
  `NotImplementedError` and `install/07-secrets-and-integrations.md`'s
  Stripe setup step ("keep `Plan.id` and the Stripe Price ID linked").
- No second provider is implemented yet — the registry has room for one,
  nothing more.

## Idempotency across providers

`ProcessedWebhookEvent.event_key` is stored as `"<provider>:<event id>"`,
so two different providers can never collide on event ID even if their ID
formats happen to overlap — see the idempotency rule in `dev/07-billing-
state-machine.md`.
