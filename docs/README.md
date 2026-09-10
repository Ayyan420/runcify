# Runcify Documentation

Runcify is an Odoo.sh-style hosting platform: customers sign up, connect a GitHub
repo, pick a stack and plan, and get automatic production + staging
environments with git-push deploys, logs, domains/SSL, and backups.

"Runcify" is this codebase's engineering codename, used throughout these
docs, image names, and env vars. It is not necessarily the product name
customers see — the actual display name, logo, and colors are configured
in the database and read at runtime. See `dev/11-branding-and-white-
label.md` before assuming any brand-facing string here is fixed.

This documentation set originally scoped the Phase 0/1 MVP:

> Signup → connect GitHub → deploy one Odoo version + one other stack (Node.js)
> → production + staging → git push deploys → live logs → default subdomain
> with SSL → basic backup/restore.

That MVP is done, and the platform has grown past it: team roles/invites,
a restricted live web shell, multiple stacks (Odoo/Node/Django/Flask/
FastAPI/Dockerfile) and database engines, custom domains, usage-based
overage billing, real monitoring/alerting, and customer-facing
notifications are all real and tested today — see the root
[`README.md`](../README.md#whats-real-vs-stubbed-right-now) for the
current, accurate list of what's built vs. still open. Still genuinely
out of scope: cloud auto-provisioning, automatic multi-region failover,
and full-server/VM snapshots — see that same section for details.

## Structure

- **[`user/`](user/)** — how a customer uses Runcify. Write these pages as if
  they'll be published as your actual help center.
- **[`dev/`](dev/)** — how Runcify is built internally: architecture, data
  model, APIs, the deployment pipeline, security model. For you and anyone
  who joins you.
- **[`install/`](install/)** — step by step, bare server to a running
  platform. Follow in order; each file assumes the previous one is done.

## Reading order

If you're starting from zero, read in this order:
1. `dev/01-architecture-overview.md` — the mental model
2. `dev/03-data-model.md` — the entities everything else refers to
3. `install/01-prerequisites.md` through `install/08-first-deployment-smoke-test.md` — get a real instance running
4. `user/01-getting-started.md` onward — validate the experience matches what you built
5. Remaining `dev/` files as you implement each subsystem

## Keeping this accurate

These docs describe the MVP as designed, not yet as built. As you implement
each piece, update the corresponding file in the same commit — a doc that
drifts from the code is worse than no doc, because it actively misleads the
next person (including future you).
