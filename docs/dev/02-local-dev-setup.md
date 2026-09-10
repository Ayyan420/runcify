# Local Development Setup

Goal: run the Runcify backend, frontend, and job queue on your laptop, talking
to a **local** deployment engine so you can test the deploy flow without
touching your real server or real customer data.

## Prerequisites

- Docker + Docker Compose
- Python 3.12+, Node 20+
- `git`

## 1. Clone and configure

```bash
git clone <your-repo-url> runcify
cd runcify
cp .env.example .env
```

Fill in `.env` with local values (see `install/07-secrets-and-integrations.md`
for what each key means — locally you can use test/sandbox values for
everything: a GitHub App in test mode, Stripe test-mode keys).

## 2. Start the infrastructure dependencies

```bash
docker compose -f docker-compose.dev.yml up -d postgres valkey coolify
```

This brings up:
- PostgreSQL (Runcify's own database — not customer databases)
- Valkey (Celery broker/result backend)
- A local Coolify instance (the deployment engine, running against your
  local Docker daemon so it can deploy real containers on your machine)

## 3. Backend

```bash
cd backend
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python manage.py migrate
python manage.py createsuperuser   # for the Ops Panel / Django Admin
python manage.py runserver
```

In a second terminal, start the Celery worker (deploys, backups, and
subscription checks all run here, never inline in a request):

```bash
celery -A runcify worker -l info
```

## 4. Frontend

```bash
cd frontend
npm install
npm run dev
```

Dashboard is now at `http://localhost:5173`, API at `http://localhost:8000`.

## 5. Simulating a GitHub push locally

GitHub can't reach `localhost` for webhooks. Use a tunnel during development:

```bash
ngrok http 8000
```

Set the tunnel URL as your GitHub App's webhook URL in its test-mode
settings. Push to a test repo and confirm a Deployment row appears and a
Celery job picks it up.

## 6. Running the test suite

```bash
cd backend && pytest
cd frontend && npm test
```

Every PR should run the multi-tenant isolation tests specifically — see
`dev/08-security-model.md` for what those cover — before anything else,
since a regression there is the most expensive kind of bug to ship.

## What's intentionally different from production locally

- Local Coolify targets your own Docker daemon, not a fleet of remote
  servers — the deployment engine adapter code is identical either way,
  only Coolify's server registration differs.
- No Prometheus/Grafana/Loki locally by default — logs go to stdout/Docker
  logs instead. Bring up `docker-compose.dev.yml --profile monitoring` if
  you're specifically working on the logs/metrics feature.
- Stripe runs in test mode with the CLI's webhook forwarder:
  `stripe listen --forward-to localhost:8000/api/webhooks/stripe/`
