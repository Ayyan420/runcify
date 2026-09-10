# Runcify Documentation

Runcify is an Odoo.sh-style hosting platform: customers sign up, connect a GitHub
repo, pick a stack and plan, and get automatic production + staging
environments with git-push deploys, logs, domains/SSL, and backups.

"Runcify" is this codebase's engineering codename, used throughout these
docs, image names, and env vars. It is not necessarily the product name
customers see — the actual display name, logo, and colors are configured
in the database and read at runtime. See `dev/11-branding-and-white-
label.md` before assuming any brand-facing string here is fixed.

This documentation set covers the **Phase 0 + Phase 1 (MVP) scope only** —
what you need to build and ship the first real milestone:

> Signup → connect GitHub → deploy one Odoo version + one other stack (Node.js)
> → production + staging → git push deploys → live logs → default subdomain
> with SSL → basic backup/restore.

Explicitly **out of scope** for this doc set (documented later, once built):
team roles/invites, live web shell, multiple Odoo versions, multiple regions/
servers, custom domains, usage-based billing. These are real features in the
long-term plan — they just aren't part of the first thing you ship, so
documenting them now would describe a product that doesn't exist yet.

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
