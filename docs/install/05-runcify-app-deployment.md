# Deploying Runcify Itself

This deploys the platform's own services — not customer apps. These run as
a plain Docker Compose stack on the app server, routed through the same
Traefik instance set up in `install/03-traefik-dns-ssl.md`.

## docker-compose.prod.yml (shape)

```yaml
services:
  postgres:
    image: postgres:16
    volumes: ["runcify-postgres-data:/var/lib/postgresql/data"]
    env_file: .env.prod
    networks: [runcify-internal]

  valkey:
    image: valkey/valkey:8
    networks: [runcify-internal]

  backend:
    image: <your-registry>/runcify-backend:<tag>
    env_file: .env.prod
    depends_on: [postgres, valkey]
    networks: [runcify-internal, traefik-public]
    labels:
      - "traefik.enable=true"
      - "traefik.http.routers.runcify-api.rule=Host(`runcify.yourdomain.com`) && PathPrefix(`/api`)"
      - "traefik.http.routers.runcify-api.tls.certresolver=letsencrypt"

  celery-worker:
    image: <your-registry>/runcify-backend:<tag>
    command: celery -A runcify worker -l info
    env_file: .env.prod
    depends_on: [postgres, valkey]
    networks: [runcify-internal]

  celery-beat:
    image: <your-registry>/runcify-backend:<tag>
    command: celery -A runcify beat -l info
    env_file: .env.prod
    depends_on: [postgres, valkey]
    networks: [runcify-internal]

  frontend:
    image: <your-registry>/runcify-frontend:<tag>
    networks: [traefik-public]
    labels:
      - "traefik.enable=true"
      - "traefik.http.routers.runcify-web.rule=Host(`runcify.yourdomain.com`)"
      - "traefik.http.routers.runcify-web.tls.certresolver=letsencrypt"

networks:
  runcify-internal:
    internal: true       # backend/db/queue never directly internet-reachable
  traefik-public:
    external: true
```

`celery-beat` is what drives the scheduled jobs referenced in
`dev/07-billing-state-machine.md` (nightly reconciliation) and
`dev/10-operations-runbook.md` (backup checks) — it must be running as its
own single instance (never scale it beyond 1 replica, or scheduled jobs
fire multiple times).

## First-time setup

```bash
cp .env.prod.example .env.prod    # fill in real values, see install/07-secrets-and-integrations.md
docker compose -f docker-compose.prod.yml up -d postgres valkey
docker compose -f docker-compose.prod.yml run --rm backend python manage.py migrate
docker compose -f docker-compose.prod.yml run --rm backend python manage.py createsuperuser
docker compose -f docker-compose.prod.yml up -d
```

## Verify

```bash
curl https://runcify.yourdomain.com/api/healthz/
```

Log into the frontend at `https://runcify.yourdomain.com`, and log into
`/admin/` (Django Admin — your MVP Ops Panel, per `dev/01-architecture-
overview.md`) with the superuser you just created.

## Deploying updates later

Build a new image tag, then:

```bash
docker compose -f docker-compose.prod.yml pull
docker compose -f docker-compose.prod.yml run --rm backend python manage.py migrate
docker compose -f docker-compose.prod.yml up -d --no-deps backend celery-worker celery-beat frontend
```

Run migrations before swapping the running containers, and keep this
deploy process separate in your head from the *customer* deploy pipeline in
`dev/05-deployment-engine-adapter.md` — Runcify deploying itself is plain
Compose; customer apps go through Coolify.

Next: `install/06-monitoring-stack-setup.md`.


## Where data lives

`docker-compose.prod.yml` keeps these on named Docker volumes, so they survive redeploys:

| Volume | Holds |
|---|---|
| `runcify_postgres_data` | the database |
| `runcify_private` | payment receipts and support attachments |
| `runcify_backups` | customer backups, when the backup target is "Local directory" (the default) |
| `runcify_media`, `runcify_static` | uploaded logos and collected static files |

Back up the volumes with your normal server backups. A local backup folder is on the same machine as the apps, so it does not protect against losing the server: in the admin, under Branding & platform, point backups at S3-compatible storage or Google Drive. The admin home shows a reminder until you do.
