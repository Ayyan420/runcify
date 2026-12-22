# Runcify Documentation

Runcify is a managed hosting platform: customers sign up, connect a GitHub
repo, pick a stack and plan, and get automatic production + staging
environments with git-push deploys, logs, domains/SSL, and backups.

"Runcify" is this codebase's engineering codename, used throughout these
docs, image names, and env vars. It is not necessarily the product name
customers see — the actual display name, logo, and colors are configured
in the database and read at runtime. See `dev/11-branding-and-white-
label.md` before assuming any brand-facing string here is fixed.

The platform has grown well past that first scope: teams and custom roles, a browser and SSH shell, six stacks plus Odoo Enterprise, many database engines, custom domains, bank-transfer and card billing, monitoring, cloud server provisioning, DNS automation and snapshots. The root [`README.md`](../README.md) has the current feature list and its [known limits](../README.md#known-limits).

## Structure

- **[`user/`](user/)** — how a customer uses Runcify. Write these pages as if
  they'll be published as your actual help center.
- **[`dev/`](dev/)** — how Runcify is built internally: architecture, data
  model, APIs, the deployment pipeline, security model. For you and anyone
  who joins you.
- **[`admin/`](admin/)** — how an operator configures and customizes the platform: the admin panel, every setting, stacks and Dockerfiles, plans and sizing, theming.
- **[`install/`](install/)** — step by step, bare server to a running
  platform. Follow in order; each file assumes the previous one is done.

## Operator guides (start here)

1. [Admin panel guide](admin/01-admin-panel-guide.md)
2. [Configuration reference](admin/02-configuration-reference.md)
3. [Stacks, presets and Dockerfiles](admin/03-stacks-presets-and-dockerfiles.md)
4. [Plans, pricing and sizing](admin/04-plans-pricing-and-sizing.md)
5. [Customizing the look](admin/05-customizing-theme-and-ui.md)

## Reading order

If you're starting from zero, read in this order:
1. `dev/01-architecture-overview.md` — the mental model
2. `dev/03-data-model.md` — the entities everything else refers to
3. `install/01-prerequisites.md` through `install/08-first-deployment-smoke-test.md` — get a real instance running
4. `user/01-getting-started.md` onward — validate the experience matches what you built
5. Remaining `dev/` files as you implement each subsystem

## Keeping this accurate

Update the matching file in the same pull request as the code. A doc that drifts from the code misleads the next person.
