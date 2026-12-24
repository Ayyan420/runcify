# Billing & Trial State Machine

## Subscription states

```
trialing --(payment succeeds)--> active
trialing --(trial over, no payment)--> expired
expired --(payment succeeds)--> active
awaiting_payment --(payment succeeds)--> active
active --(payment fails)--> past_due
past_due --(payment succeeds)--> active
past_due --(grace period elapses, still unpaid)--> grace --> suspended
suspended --(payment succeeds)--> active
active/suspended --(the card subscription ends)--> cancelled
cancelled --(pays again)--> active
```

Rules:
- **Payment webhooks are authoritative.** Never change `status` from a
  browser redirect (Stripe Checkout's "success" URL). Only a verified
  `checkout.session.completed` / `invoice.paid` / `invoice.payment_failed`
  webhook event may transition `status`.
- **Idempotent webhook handling.** Stripe retries webhook delivery. Key
  processed events by Stripe's event ID in a small `ProcessedWebhookEvent`
  table; if you've seen the ID before, acknowledge 200 and do nothing else.
  This prevents duplicate subscriptions/invoices from retried deliveries.
  The mark and the change are saved together: if applying an event fails, the
  answer is 500 and the next delivery is handled as new.
- **Never charge for something that is gone.** Deleting a project ends its card
  subscription (`billing.tasks.stop_charging`), and so does paying again with a
  new one. The nightly job tries again for deleted projects and e-mails staff
  while one cannot be ended.
- **`cancelled` stops the apps and keeps the data.** Paying again starts them.
- **Recheck status immediately before any destructive action.** The nightly
  expiry job (below) must re-fetch the Subscription's current status right
  before purging, not rely on a status it read hours earlier — a payment
  that lands in the gap must win the race.

## The nightly job

`billing.tasks.nightly_reconciliation` runs at 02:00. Before anything that removes or stops, it reads the state again, so a payment that arrived a moment ago wins.

| State | After | What happens |
|---|---|---|
| `trialing` | `trial_ends_at` (default 7 days) | `expired`: apps stop. Reminders went out 14, 7, 3 and 1 day before, as far as the trial is that long |
| `expired` | "Trial grace days" (7) | Apps and databases are removed |
| `awaiting_payment` | "Unpaid start days" (7) | Reminders 3 days and 1 day before, then the project is removed. Not while a bank receipt waits for approval |
| `past_due` | half of "Suspend after days" (14) | `grace`: a firmer reminder |
| `grace` | "Suspend after days" | `suspended`: apps stop, data and backups stay. Nothing removes a suspended project by itself |

The same job ends card subscriptions of deleted projects, puts add-ons and the region on the next card invoice, handles the end of bank-transfer periods, and sends reminders for invoices staff wrote.

The customer's GitHub repository is never touched.

## Changing the plan

`SubscriptionChangePlanView` checks that the project fits the new plan, changes the price at the payment provider, then deploys with the new limits. A plan with its own server is charged first and set up after that.

## Plans without a trial, and limits

A project on a plan without a trial starts as `awaiting_payment`: it is set up but nothing runs. The first payment (card or an approved bank transfer) deploys it. If nobody pays within "Unpaid start days" it is removed; no customer data exists at that point.

The number of days in every step (trial, reminders, grace, stop, removal) and the number of trials per customer are fields of Platform configuration in the admin.

## What a period costs

`billing/pricing.py` holds the one sum: plan price, add-ons, and the region (a plan's own price there, or the region's surcharge; a free plan stays free). The pages show it, a bank transfer asks for it, and for cards `bill_extras` puts everything beyond the plan price on the next Stripe invoice, once per period. `current_period_end` comes from Stripe's paid invoices.
