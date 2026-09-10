# Monitoring & Logging Internals

## Components

- **Prometheus** — scrapes host-level metrics (CPU/RAM/disk/network, via
  `node_exporter`) and container-level metrics (via `cAdvisor`).
- **Grafana** — private dashboards for you/staff only. Customers never get
  a Grafana login.
- **Grafana Alloy** — collects container stdout/stderr and ships it to Loki
  (Alloy is the current recommended agent; Promtail is end-of-life, don't
  start a new build on it).
- **Loki** — stores logs, queryable by label (project/environment/container).

## How the customer dashboard gets "their" logs and metrics without touching Grafana

The Runcify API is the only thing with Prometheus/Loki credentials. A request
like `GET /environments/{id}/logs/` does, server-side:

1. Authorize: does the requesting user's Workspace own this Environment?
2. Translate `{id}` into Loki label selectors scoped to exactly that
   environment's containers (e.g. `{project="acme-erp", environment="prod"}`).
3. Query Loki with those labels, return only matching lines to the client.

The customer's browser never gets a Loki or Prometheus query endpoint
directly — every query is server-mediated and pre-scoped. This is what
makes "customer dashboards must only expose their own metrics" true instead
of just documented.

## Live tail

`GET /environments/{id}/logs/stream/` is a WebSocket that keeps an open
Loki tail query (scoped as above) and forwards new lines to the client as
they arrive. Close the Loki-side query when the WebSocket disconnects —
don't leak open tail queries.

## Labeling convention

Every container the deployment engine starts must carry consistent labels
so Alloy/Prometheus/cAdvisor can attribute data correctly:

```
project_id=<uuid>
environment_id=<uuid>
environment_kind=production|staging
stack=odoo|node|...
```

Set these as Docker labels at container-creation time (via the deployment
engine adapter) — retrofitting labels onto already-running containers is
painful, get this right from the first deploy.

## Retention

MVP: fixed retention regardless of plan (e.g. 7 days of logs, 30 days of
metrics) — per-plan retention tiers are a Phase 2+ pricing feature, not
something to build before you have real usage data to size it against.

## Alerts (MVP: minimal, staff-facing only)

Wire Prometheus Alertmanager for the handful of alerts that actually matter
at MVP scale:
- Host disk >85%
- A container repeatedly restarting (crash loop)
- A Deployment stuck in `building`/`deploying` past a timeout

Route these to yourself (email/Slack webhook) — customer-facing alerting
("your app is down") is a later phase once you have enough environments
running for it to be worth building a UI around.

## Secret scrubbing

Application stdout can accidentally contain secrets (a misconfigured
logger, a stack trace with a connection string). MVP mitigation: never log
raw environment variable values in your own entrypoint scripts, and treat
anything captured into Loki as sensitive-adjacent — restrict who on staff
can query raw logs across all tenants, same bar as production DB access.
