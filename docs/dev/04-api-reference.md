# API Reference (MVP scope)

Base URL: `https://runcify.yourdomain.com/api/`. All endpoints require
`Authorization: Bearer <token>` except `/auth/*`, `/webhooks/*`, and
`/branding/`. All list/detail endpoints are scoped to the authenticated
user's Workspace — see the multi-tenant query rule in `dev/03-data-model.md`.

## Auth

| Method | Path | Purpose |
|---|---|---|
| POST | `/auth/signup/` | Create User + Workspace, send verification email |
| POST | `/auth/verify-email/` | Confirm email with token |
| POST | `/auth/login/` | Returns access/refresh token pair |
| POST | `/auth/refresh/` | Exchange refresh token |
| GET | `/auth/me/` | The logged-in user's identity + workspace name — used by the frontend app shell so it doesn't decode the JWT client-side |

## GitHub connection

| Method | Path | Purpose |
|---|---|---|
| GET | `/github/install-url/` | Returns the GitHub App install URL to redirect the user to |
| GET | `/github/callback/` | GitHub redirects here post-install; exchanges for installation_id |
| GET | `/github/repos/` | Lists repos Runcify is authorized for, for this installation |
| GET | `/github/templates/` | Lists starter-template repos available per stack, for "create a new repository" |
| GET | `/github/oauth-url/` | Returns the GitHub user-authorization URL; only needed for the create-new-repo path |
| POST | `/github/create-repo/` | Creates a repo from a template under the customer's account, adds it to the installation |

## Branding

| Method | Path | Purpose |
|---|---|---|
| GET | `/branding/` | Public, unauthenticated. Returns `product_name`, `logo_url`, `favicon_url`, `primary_color`, `support_email` from `BrandConfig` — the frontend fetches this on load rather than hardcoding any brand values. See `dev/11-branding-and-white-label.md`. |

## Plans

| Method | Path | Purpose |
|---|---|---|
| GET | `/plans/?stack=` | List active plans, optionally filtered to a stack (used by the "choose your plan" step in `user/03-deploying-a-project.md`) |

## Projects

| Method | Path | Purpose |
|---|---|---|
| POST | `/projects/` | Create project: stack, stack_version, repo, plan_id, billing_period |
| GET | `/projects/` | List projects in the current workspace |
| GET | `/projects/{id}/` | Project detail incl. environments, subscription status |
| DELETE | `/projects/{id}/` | Soft-delete; tears down environments (see `dev/07-billing-state-machine.md` for the trial/expiry purge flow) |

`POST /projects/` is where plan validation happens server-side: the chosen
plan must satisfy the stack's minimum resource requirements (e.g. Odoo
production plans must meet the CPU/RAM floor) — reject with a 400 if not,
never rely on the frontend having enforced this.

## Environments & deployments

| Method | Path | Purpose |
|---|---|---|
| GET | `/projects/{id}/environments/` | List (production, staging) |
| GET | `/environments/{id}/deployments/` | Deployment history, newest first |
| GET | `/deployments/{id}/` | Status, commit, image ref, timestamps |
| POST | `/environments/{id}/deploy/` | Manual trigger (redeploys current branch HEAD) |
| GET | `/environments/{id}/logs/?since=` | Recent runtime log lines (proxied from Loki, scoped) |
| GET | `/environments/{id}/logs/stream/` | WebSocket, live tail |

## Webhooks (unauthenticated by bearer token — verified by signature instead)

| Method | Path | Purpose |
|---|---|---|
| POST | `/webhooks/github/` | Push events; verified via GitHub App webhook secret |
| POST | `/webhooks/<provider>/` | Payment lifecycle events; verified via that provider's own signature scheme. `<provider>` is `stripe` for MVP — see `dev/14-payment-providers.md` for how a second provider slots into the same generic route. |

Both webhook handlers must be idempotent (see the idempotency-key note in
`dev/05-deployment-engine-adapter.md` for GitHub, and the "payment webhooks
are authoritative" rule in `dev/07-billing-state-machine.md` for payments).

## Domains

| Method | Path | Purpose |
|---|---|---|
| GET | `/environments/{id}/domain/` | The default `<project>-<env>.apps.yourdomain.com` hostname + SSL status |

Custom domain endpoints are Phase 2 — not in MVP.

## Backups

| Method | Path | Purpose |
|---|---|---|
| GET | `/environments/{id}/backups/` | List BackupRecords |
| POST | `/environments/{id}/backups/` | Trigger a manual backup |
| POST | `/backups/{id}/restore/` | Restore into a new environment (never in place — see `dev/06-odoo-pipeline.md` restore philosophy) |

## Billing

| Method | Path | Purpose |
|---|---|---|
| GET | `/projects/{id}/subscription/` | Status, plan, trial_ends_at, current_period_end |
| POST | `/projects/{id}/subscription/checkout/` | Creates a Stripe Checkout session |

## Conventions

- Every mutating endpoint writes an `AuditEvent` (see `dev/03-data-model.md`).
- Pagination: cursor-based (`?cursor=`), not offset, for anything that can
  grow unbounded (deployments, logs, audit events).
- Errors: `{"error": {"code": "...", "message": "..."}}`, stable machine-
  readable `code` values — the frontend should never string-match `message`.
