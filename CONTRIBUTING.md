# Contributing

Thanks for helping. The short version: small pull requests, with a test.

## Set up

```bash
docker compose -f docker-compose.dev.yml up -d      # Postgres + Valkey
cd backend
python3.12 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
python manage.py migrate
python manage.py setup_runcify --admin-email you@example.com
python manage.py runserver
```

In another terminal: `cd frontend && npm install && npm run dev`.
`DEPLOYMENT_ENGINE=fake` (the default in `.env.example`) simulates deploys, so
you can work on the UI without Docker access. Use `docker` to deploy for real.

## Before you open a pull request

```bash
cd backend && python manage.py test --noinput   # all must pass
cd frontend && npx tsc -b && npm run build      # typecheck and build
```

CI runs the same. A bug fix should come with a test that fails without it.

## Conventions

- Anything a customer can reach is scoped to their own projects, and someone
  else's object is a 404, not a 403. Add a test for that when you add an endpoint.
- Secrets are encrypted at rest (`EncryptedCharField`) and never returned by the API.
- A failure is reported as a failure. No "warn and continue" paths in deploys or backups.
- Settings that an operator may want to change live in the database (Django admin),
  not in code. Do not hardcode brand names or domains.
- Update the doc under `docs/` when behaviour changes.

## Reporting a security problem

Do not open a public issue. See [SECURITY.md](SECURITY.md).
