# Runcify

An Odoo.sh-style PaaS: customers connect a GitHub repo, pick a stack
(Odoo, Node.js, Django, Flask, FastAPI, or a raw Dockerfile) and a plan,
and get production + staging environments with git-push deploys, branch
promotion (merge/rebase), automated backups with protected production
restore, live monitoring/logs, a restricted shell, custom domains with
automatic SSL, team roles, and subscription billing — all from one
dashboard. See [`docs/`](docs/) for the full product and engineering
documentation.

Django + DRF backend, React (Vite + TS) frontend, Celery-driven deploy
pipeline behind a swappable deployment engine adapter (Coolify today), real
Prometheus/Alertmanager monitoring and alerting, Stripe billing.

## What's built

- **Deploy pipeline**: GitHub App install → webhook-triggered builds →
  queue → build → deploy → health check, with live logs and full
  deployment history.
- **Environments**: production, staging (Odoo.sh-style drag-to-promote
  branch board with a real merge/rebase choice), and on-demand development
  environments per branch — each scheduled onto a server by real free
  capacity, staying in the project's own region.
- **Backups**: automatic (real grandfather-father-son daily+weekly
  retention) and manual, download, restore-to-staging from any past
  backup, and an OTP-gated restore-to-production (the code goes to the
  workspace owner, not whoever clicks the button) — plus a one-click
  "refresh staging from production" that neutralizes outbound integrations
  for real.
- **Infrastructure placement**: a shared-server pool bin-packed by free
  RAM, or a plan-level "dedicated server" tier pinned to one workspace;
  every new project's environments are grouped into their own deployment-
  engine project for clean per-customer organization.
- **Notifications**: real customer-facing dashboard alerts (backup/deploy
  failures, trial ending, payment past due) plus an operator channel to
  message one project or broadcast to every active project at once.
- **Billing**: Stripe-backed plans/subscriptions, trial reminders, nightly
  overage billing for extra staging/storage/RAM, self-service plan
  changes — pricing shown on the public site is read from the same real
  `Plan`/`PricingRule` data the backend uses, never hardcoded.
- **Ops**: Django Admin as the control panel, real Prometheus + cAdvisor +
  node-exporter + Alertmanager monitoring/alerting, a CI workflow
  (backend tests + frontend typecheck), and the platform's own database
  backs itself up on a schedule too.

## Quickstart (local dev)

```bash
docker compose -f docker-compose.dev.yml up -d   # Postgres + Valkey

cd backend
python3.12 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env   # then adjust POSTGRES_PORT/VALKEY_URL if 5432/6379 are already taken locally
python manage.py migrate
python manage.py createsuperuser
python manage.py runserver

# separate terminal
source .venv/bin/activate && celery -A runcify worker -l info

# separate terminal
cd frontend
npm install
npm run dev
```

Frontend: http://localhost:5173 · API: http://localhost:8000/api · Ops
Panel (Django Admin): http://localhost:8000/admin/

Full walkthrough: [`docs/dev/02-local-dev-setup.md`](docs/dev/02-local-dev-setup.md).
Production install: [`docs/install/`](docs/install/).

## What's real vs. stubbed right now

Real and tested end-to-end against an actual running Coolify instance (not
an in-memory fake) — real container builds, real deploys, real health
checks, real teardown on project delete freeing real server capacity:
signup/login (JWT, Google ID token, and passwordless email-code/OTP login
via `/api/auth/email-otp/`), DB-driven branding (`/api/branding/` —
logo/favicon upload, SEO title/description/og-image, footer social links,
public team roster, all editable from Django Admin with no code change), a
persisted contact-form inbox (`branding.ContactMessage`, visible in Django
Admin regardless of whether the notification email succeeds), project
creation with server-side plan validation and real capacity-aware,
region-aware server placement (shared pool bin-packed by free RAM, or a
plan-level dedicated-server tier), automatic production+staging
environment provisioning with collision-safe default domains grouped into
their own deployment-engine project per customer project, custom-domain
SSL — either automatic or a customer-uploaded certificate
(`POST .../domains/{id}/ssl/`) — the Celery deploy pipeline (queue → build
→ deploy → health check → status update), deployment history, live
logs/metrics, the audit trail, real GitHub App API calls (JWT →
installation token → repo listing/creation/branch creation/merge/rebase-
via-PR, drag-to-promote in the dashboard), real Stripe Checkout session
creation wired into the existing webhook/state machine plus self-service
plan upgrades (`PATCH .../subscriptions/{id}/change-plan/`) and nightly
overage billing for extra staging/storage/RAM usage beyond a plan's
included amount, the Odoo-specific pipeline (pre-update backup → build →
maintenance window → targeted module update → health check → automatic
rollback on failure), "refresh staging from production" (real snapshot +
restore + neutralization), owner-approved restore-to-production (an
emailed one-time code goes to the workspace owner regardless of who's
requesting, distinct from the unguarded restore-to-staging path — which
can restore from any past backup, not just the latest), real weekly/daily
grandfather-father-son backup retention, a restricted non-root shell into
the customer's own container, customer-facing dashboard notifications
(automated triggers plus an operator broadcast-to-one-or-all-projects
channel), real Prometheus/Alertmanager monitoring and alerting, and
pluggable backup storage (local directory or S3-compatible, selected in
Platform configuration) behind `environments/backup_storage.py`.

Real gaps, not yet built:
- **Cloud auto-provisioning** — adding server capacity (Linode/AWS/etc.)
  is a real, repeatable manual process today (provision the VM, connect it
  to Coolify as a remote server, register a `Server` row) — there's no
  "connect your cloud account and we provision it" flow yet.
- **Automatic cross-region failover** — backups are real and off-node
  (S3-compatible storage, once configured), so manual disaster recovery
  onto a new server works today; there's no automatic standby/traffic
  cutover if a region goes down.
- **Full-server/VM snapshots** — per-project database+filestore backups
  are real; whole-disk provider-level snapshots are a separate, unbuilt
  feature.
- **Google Drive backup target** — `local_directory` and `s3` are real;
  `google_drive` returns a clear 503 until that OAuth flow is built.
- **Broadcast-only-to-a-subset targeting** — the operator can message one
  project or every active project; there's no filtered "all projects on
  plan X" targeting yet.
- **`gmail_oauth`/`microsoft_oauth` transactional email** (`branding/email_delivery.py`) —
  real Gmail API / Microsoft Graph calls authenticated via a refresh token
  from a Google Cloud Console / Azure Portal OAuth app; this still needs
  that app registered and its refresh token obtained once through the
  provider's own consent screen before it can send anything. The plain
  SMTP providers (`custom_smtp`/`gmail`/`outlook`/`ses`/`azure`) need no
  such setup beyond a working mailbox and are the simpler default.
- Everything that inherently needs your live credentials to verify
  end-to-end (a real GitHub App install, a real Stripe account, a real
  cloud provider account, a real Coolify server) — the code paths are
  written and fail cleanly (4xx/503 with a message) when unconfigured, but
  nobody can claim they're "tested" against the real third party without
  those credentials.
