# Prerequisites

Gather all of these before starting `install/02-server-provisioning-ansible.md`.

## To buy / register

| Item | Notes | Cost |
|---|---|---|
| A server | See sizing below | Real cost — this is your main recurring expense |
| A domain name | e.g. `yourdomain.com` | ~$10-15/yr |
| S3-compatible object storage | Backblaze B2 or Wasabi recommended (cheap, S3 API-compatible) | A few $/month, scales with backup volume |
| Stripe account | Live mode for real payments, test mode for development | Free to create; ~2.9%+$0.30 per transaction when live |

Everything else in the stack (Docker, Traefik, Django, React, PostgreSQL,
Celery, Valkey, Coolify, Prometheus, Grafana, Loki, Alloy, Ansible, Let's
Encrypt, Railpack) is free, open-source software — no license cost.

## Server sizing (MVP, single server)

Rough starting point for a pilot with a handful of customer projects —
validate against your actual Odoo workloads before committing to a size:

- 8-16 vCPU
- 32-64 GB RAM
- NVMe SSD storage, 200GB+ (customer data + Docker images + build cache)
- A provider with hourly/monthly billing so you can resize before you're
  locked into a long commitment (Hetzner, DigitalOcean, OVH are common
  choices for this kind of workload; any KVM-based VPS provider works)

This runs your own platform (Django, Postgres, Redis, Coolify, monitoring
stack) *and* customer containers on the same box for MVP — see
`dev/01-architecture-overview.md` for why that's fine at this stage and
`dev/10-operations-runbook.md` for when to split.

## Accounts and credentials to set up

- **GitHub App**: register one at `github.com/settings/apps/new` (or your
  GitHub org's equivalent). You'll need its App ID, private key, and
  webhook secret — details in `install/07-secrets-and-integrations.md`.
- **DNS provider with an API** (Cloudflare, Route53, etc.) — required for
  the wildcard `*.apps.yourdomain.com` certificate via Let's Encrypt's
  DNS-01 challenge. HTTP-01 alone won't cover a wildcard.
- **SSH key pair** for Ansible to provision the server.

## Local tooling (on your machine, not the server)

- `ansible` (for provisioning)
- `docker` + `docker compose` (for local dev, per `dev/02-local-dev-setup.md`)
- `git`

## Before you proceed

Confirm you can:
- [ ] SSH into the fresh server as root or a sudo-capable user
- [ ] Create/edit DNS records for your domain (A record + API access for
      DNS-01 challenges)
- [ ] Log into your Stripe dashboard in test mode
- [ ] Log into your GitHub account with permission to create a GitHub App
