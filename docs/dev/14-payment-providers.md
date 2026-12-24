# Payment providers

The billing code talks to one interface, `PaymentProvider` in `billing/providers/base.py`. Stripe is the provider that is built in (`stripe_provider.py`). Bank transfer is separate, because a person approves it (`billing/manual.py`).

## What a provider does

| Method | Used for |
|---|---|
| `create_checkout_session` | The page where a customer pays for a project |
| `create_invoice_checkout` | The page to pay an invoice staff wrote |
| `verify_webhook` | Checks the signature and turns the message into a `ProviderEvent` |
| `paid_until` | Until when the customer has paid |
| `change_subscription_plan` | Moves to another price, optionally charging the difference at once |
| `create_addon_invoice_item`, `charge_addon_now` | Add-ons on the next invoice, or now |
| `cancel_subscription` | Stops charging |

`billing/webhooks.py` only sees the `ProviderEvent`: its id, its kind, the subscription and the amount. Only a verified message changes the state of a subscription, never the page the customer returns to. The id is stored as `<provider>:<event id>`, so a message that arrives twice is applied once.

## Stripe

Set `STRIPE_SECRET_KEY` and `STRIPE_WEBHOOK_SECRET`, add the webhook, and give each plan its Stripe price ids in the admin. Steps: [secrets and integrations](../install/07-secrets-and-integrations.md).

## Adding a provider

1. Write the class in `billing/providers/<name>_provider.py`.
2. Add it to `_PROVIDERS` in `registry.py`. Its webhook address is then `/api/webhooks/<name>/`.
3. Give it tests like the ones in `billing/test_pricing.py`.
