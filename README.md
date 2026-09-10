# Runcify

Odoo.sh-style hosting platform — see [`docs/`](docs/) for the full product
and engineering documentation. This is the Phase 0/MVP implementation:
Django + DRF backend, React frontend, Celery-driven deploy pipeline behind
a swappable deployment engine adapter.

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

Real and tested end-to-end: signup/login (JWT, Google ID token, and
passwordless email-code/OTP login via `/api/auth/email-otp/`), DB-driven
branding (`/api/branding/` — logo/favicon upload, SEO title/description/
og-image, footer social links, public team roster, all editable from
Django Admin with no code change), a persisted contact-form inbox
(`branding.ContactMessage`, visible in Django Admin regardless of whether
the notification email succeeds), project creation with server-side plan
validation, automatic production+staging environment provisioning with
collision-safe default domains, custom-domain SSL — either automatic or a
customer-uploaded certificate (`POST .../domains/{id}/ssl/`) — the Celery
deploy pipeline (queue → build → deploy → health check → status update)
against an in-memory `FakeEngine`, deployment history, logs endpoint, the
audit trail, real GitHub App API calls (JWT → installation token → repo
listing/creation/branch creation/merge/rebase-via-PR), real Stripe
Checkout session creation wired into the existing webhook/state machine
plus self-service plan upgrades (`PATCH .../subscriptions/{id}/change-plan/`)
and nightly overage billing for extra staging/storage/RAM usage beyond a
plan's included amount, the Odoo-specific pipeline (pre-update backup →
build → maintenance window → targeted module update → health check →
automatic rollback on failure), "refresh staging from production" (real
snapshot + restore + neutralization record), owner-approved
restore-to-production (an emailed one-time code gates restoring a backup
onto the live production environment, distinct from the unguarded
restore-to-staging path), and pluggable backup storage (local directory or
S3-compatible, selected in Platform configuration) behind
`environments/backup_storage.py`.

Deliberately incomplete until a live install is configured:
- **Coolify deployment engine live verification** (`deployment_engine/coolify_engine.py`) —
  app create/update/deploy/start/stop/delete, env-var sync, and built-in
  open-source database provisioning are wired through Coolify's HTTP API.
  Database dump/restore uses standard open-source CLI tools (`pg_dump`,
  `psql`, `mysqldump`, `mysql`, `mongodump`, `mongorestore`) when the
  internal DB URL is reachable from the backend worker. This still must be
  verified against your real Coolify server, network, and installed backup
  tools before customer traffic.
- **Odoo filestore backup/restore and remote module updates** — database
  movement is wired, but Odoo filestore tar/untar and `odoo -u <modules>`
  remote execution inside the live app container still need the final
  Coolify/container exec implementation.
- **Google Drive backup target** — `local_directory` and `s3` are real;
  `google_drive` returns a clear 503 until that OAuth flow is built.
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
