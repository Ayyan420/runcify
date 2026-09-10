# Architecture Overview

## The mental model

Two products, one team, kept logically separate from day one:

1. **Runcify** — the customer-facing platform (signup, GitHub connect, deploy,
   logs, domains, billing status). This is what customers log into.
2. **Ops Panel** — your internal tool (customers, subscriptions, invoices,
   server capacity, support actions). This is what you and staff log into.
   For MVP this is just Django Admin on the same database, with a separate
   staff-only login — not a full second product yet.

Neither system talks directly to Docker. Both go through a **deployment
engine adapter** — a thin internal module that wraps whatever engine
actually runs containers (Coolify, chosen per `dev/05-deployment-engine-adapter.md`).
This is the single most important boundary in the system: it means your
business logic (who can deploy what, quotas, billing) never gets tangled
with container lifecycle logic, and you can swap the underlying engine later
without rewriting the product.

## MVP request flow

```
Customer browser
      |
      v
React dashboard  --calls-->  Django API (DRF)  <--reads/writes--  PostgreSQL
                                    |
                                    | enqueues job
                                    v
                              Redis (Valkey) queue
                                    |
                                    v
                              Celery worker
                                    |
                                    v
                    Deployment engine adapter (deploy/stop/logs/inspect)
                                    |
                                    v
                         Coolify API  -->  Docker on the app server
                                    |
                                    v
                         Traefik (routing + Let's Encrypt SSL)
                                    |
                                    v
                         Customer's environment is reachable at
                         <project>-<env>.apps.yourdomain.com
```

Metrics and logs flow separately, out of band from the request path:

```
Docker containers --stdout/stderr--> Grafana Alloy --> Loki  (logs)
App/host metrics  --scrape-->        Prometheus            (metrics)
                                          |
                          Runcify API queries Prometheus/Loki,
                          scoped to the requesting customer's
                          environment IDs only, and returns
                          filtered results to the dashboard.
```

Customers never get direct Grafana/Loki/Prometheus access — Runcify's backend
is the only thing with credentials to query them, and every query is
filtered by the environment IDs the requesting user is authorized to see.

## Why each major decision

- **Django + DRF for the API, not something more exotic**: the actual hard
  work here is accounts, permissions, subscriptions, and state machines —
  Django's ORM, admin, and migrations are built for exactly this. Odoo
  itself is proof this pattern scales to serious business software.
- **A deployment engine instead of hand-rolled Docker orchestration**:
  writing your own container lifecycle manager, build pipeline, and
  multi-server placement logic is months of work that Coolify/Dokploy have
  already solved. You reuse it through a narrow adapter interface, so your
  product logic stays yours.
- **No Kubernetes for MVP**: one or two Docker hosts behind Traefik is
  enough capacity for a real pilot, and it's operable by one person. K8s
  adds real operational weight (etcd, control plane, RBAC, networking
  plugins) that buys you nothing until you have a genuine multi-node
  scheduling problem.
- **Celery + Redis/Valkey for jobs, not synchronous requests**: a deploy can
  take minutes (build, migrate, health check). It must survive the
  customer's browser tab closing, must be retryable, and must be
  serialized per environment (see `dev/07-billing-state-machine.md` and the
  deployment lock rule in `dev/05-deployment-engine-adapter.md`).

## Environments, not servers, are the unit of isolation

Every branch a customer deploys becomes an **Environment** row (see
`dev/03-data-model.md`) with its own container(s), its own secrets, its own
routing rule, and — for Odoo — its own database. Production and staging are
just two Environments under the same Project with different policies
(protected deploys, different neutralization rules). This is the same shape
Odoo.sh, Platform.sh, and Vercel all use, and it's what makes "add a new
stack" or "add a new environment type" additive instead of a rewrite.

## MVP topology (single server)

```
                     Internet
                        |
                  [Your domain's DNS]
                *.apps.yourdomain.com --> A record --> App Server IP
                runcify.yourdomain.com  --> A record --> App Server IP
                        |
                        v
              ┌─────────────────────────┐
              │        App Server         │
              │                            │
              │  Traefik (80/443, LE SSL)  │
              │  Docker Engine             │
              │   ├── Runcify backend (Django)│
              │   ├── Runcify frontend (React)│
              │   ├── PostgreSQL (Runcify DB) │
              │   ├── Redis/Valkey         │
              │   ├── Celery worker(s)     │
              │   ├── Coolify              │
              │   ├── Prometheus + Grafana │
              │   ├── Loki + Alloy         │
              │   └── Customer containers: │
              │        Project A / prod    │
              │        Project A / staging │
              │        Project B / prod    │
              │        Project B / staging │
              └─────────────────────────┘
```

Everything — your own platform and your customers' apps — runs on one
server for MVP. This is intentional and fine for a pilot; see
`install/02-server-provisioning-ansible.md` for the sizing guidance and
`dev/10-operations-runbook.md` for what changes when you add a second server.
