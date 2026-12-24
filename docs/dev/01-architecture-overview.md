# Architecture

```
 Browser ──▶ Traefik (HTTPS) ──▶ React app ──▶ Django API ──▶ PostgreSQL
                  │                                │
                  │                          Valkey (queue, cache, locks)
                  │                                │
                  │              Celery: worker · ops · beat     termd (terminal)
                  │                                │                  │
                  │                     deployment engine ── Docker, here or over SSH
                  ▼                                ▼
          customers' apps  ◀─────────  one container per environment, with its own database
```

## The parts

| Service in `docker-compose.prod.yml` | Job |
|---|---|
| `traefik` | Receives all visitors, sends them to the right app, gets certificates |
| `backend` | The API and the admin panel. Has no access to Docker |
| `frontend` | The web app and the public site |
| `celery-worker` | Long work: deploys, backups, restores, moves, servers |
| `celery-ops` | Short work a page waits for: logs, metrics, stop, start |
| `celery-beat` | Starts the scheduled jobs (`runcify/celery.py`). Exactly one |
| `termd` | The terminal in the browser |
| `postgres`, `valkey` | The platform's own database, and its queue |

The staff console is part of the web app (`/operator`). The settings are in the Django admin (`/admin/`).

## From a push to a running app

1. GitHub sends a signed message. `github_integration/webhooks.py` finds the environments that follow the branch.
2. `environments.tasks.trigger_deployment` checks the subscription and writes a `Deployment`.
3. A worker takes the lock of the environment, so two deploys of one environment never overlap. Of several waiting pushes only the newest is built.
4. The engine builds, starts the new version beside the old one, checks its health and switches. See [Docker engine](21-docker-engine.md). Odoo has a longer order of steps, see [Odoo](06-odoo-pipeline.md).
5. The domains, DNS records and notifications follow.

## Choices

- **Environments are the unit.** Production, staging and development are the same kind of row with other rules. Each has its own container, database, variables, network and addresses.
- **One narrow engine interface** (`deployment_engine/adapter.py`). Billing and permissions never touch Docker. `docker` is the built-in engine, `fake` simulates one for development and tests, `coolify` drives an existing Coolify.
- **Only the workers and the terminal reach Docker.** The web process asks them (`ENGINE_VIA_WORKER`).
- **No Kubernetes.** Docker hosts with SSH are enough for this size, and one person can run them.
- **Settings are rows, not code**, so an operator can change the brand, plans, stacks and limits in the admin.

## One server or more

Everything can run on one server. Add servers for customers' apps later: new projects go to the one with the most free room in their region, or to a server of their own. See [servers and placement](13-infrastructure-and-placement.md) and [cloud servers](22-cloud-provisioning.md). The platform itself stays on the first server.

## Where the code is

`backend/`: `accounts` sign-in · `workspaces`, `projects` projects, teams, roles · `environments` deploys, backups, domains, monitoring, terminal · `deployment_engine` Docker · `billing` · `infrastructure` servers, regions, cloud, DNS · `github_integration` · `branding` site, settings, e-mail · `notifications` · `support` · `audit` · `core` staff console, shared pieces, commands.

`frontend/src/`: `pages`, `components`, `api`.
