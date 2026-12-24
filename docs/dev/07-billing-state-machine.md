# Billing & Trial State Machine

## Subscription states

```
trialing --(payment succeeds)--> active
trialing --(day 30, no payment)--> expired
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

## Trial flow (30 days)

```
Project created with billing_period unset, trial_ends_at = now() + 30 days
  -> status = trialing
  -> full production + staging provisioned immediately (no card required)

Daily job checks all trialing subscriptions:
  -> trial_ends_at - 14/7/3/1 days remaining -> send reminder email
  -> trial_ends_at passed AND status still trialing:
       -> re-verify no payment landed in the last few minutes (race guard)
       -> set status = expired
       -> stop routing traffic (Environment.status = stopped)
       -> start grace window before actual data deletion (recommend 7 days)
       -> after grace window: delete containers, DB, filestore, secrets,
          routing records (BackupRecords deleted per the plan's stated
          retention policy, not necessarily immediately)
       -> the customer's GitHub repository is NEVER touched — it's theirs
```

Show the exact `trial_ends_at` timestamp and what happens at expiry
*before* the trial starts (this is a user-doc requirement too — see
`user/08-billing-and-trial.md`).

## Suspension vs. expiry

These are different failure modes and should not share purge logic:
- **Trial expiry**: expected, scheduled, customer was warned repeatedly.
- **Payment failure on a paid subscription** (`past_due` → `grace` →
  `suspended`): give more warning and a longer grace period than trial
  expiry — this is a paying customer having a temporary billing problem
  (expired card, bank decline), not someone whose trial simply ran out.
  Never apply the trial's 7-day-to-deletion timeline to a suspended paid
  subscription without a materially longer grace period and direct email
  contact first.

## What the nightly reconciliation job does

1. For every `trialing` subscription past `trial_ends_at`: expire (above).
2. For every `past_due` subscription past its grace deadline: suspend.
3. For every `suspended` subscription past its deletion deadline: purge.
4. Compare active Environments against each Subscription's Plan allowance
   (e.g. more staging environments running than the plan includes) — MVP
   just flags this for manual review; usage-based billing that auto-charges
   the difference is explicitly Phase 3+, not MVP.

## MVP simplification

MVP supports exactly one Subscription per Project, one Plan choice at
creation time (no upgrades/downgrades yet — that's a manual ops-panel
action for now, not self-service). Get the state machine and webhook
handling correct first; self-service plan changes can come once the core
loop is proven.

## Plans without a trial, and limits

A project on a plan without a trial starts as `awaiting_payment`: it is set up but nothing runs. The first payment (card or an approved bank transfer) deploys it. If nobody pays within "Unpaid start days" it is removed; no customer data exists at that point.

The number of days in every step (trial, reminders, grace, stop, removal) and the number of trials per customer are fields of Platform configuration in the admin.

## What a period costs

`billing/pricing.py` holds the one sum: plan price, add-ons, and the region (a plan's own price there, or the region's surcharge; a free plan stays free). The pages show it, a bank transfer asks for it, and for cards `bill_extras` puts everything beyond the plan price on the next Stripe invoice, once per period. `current_period_end` comes from Stripe's paid invoices.
