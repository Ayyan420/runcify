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

## Technical guides

- **Understand it**: [architecture](dev/01-architecture-overview.md), [data model](dev/03-data-model.md), [API](dev/04-api-reference.md), [security](dev/08-security-model.md), [local setup](dev/02-local-dev-setup.md)
- **Deploys**: [Docker engine](dev/21-docker-engine.md), [engine interface](dev/05-deployment-engine-adapter.md), [Odoo](dev/06-odoo-pipeline.md), [Odoo Enterprise](dev/27-odoo-enterprise.md), [development environments](dev/18-development-environments.md), [staging refresh](dev/20-staging-refresh.md), [wake on visit](dev/24-wake-on-visit.md), [terminal](dev/19-restricted-shell.md)
- **Money**: [billing states](dev/07-billing-state-machine.md), [payment providers](dev/14-payment-providers.md)
- **Servers**: [placement](dev/13-infrastructure-and-placement.md), [cloud servers](dev/22-cloud-provisioning.md), [DNS and team access](dev/25-dns-and-team-access.md), [custom domains](dev/15-custom-domains.md), [backups](dev/16-backup-schedules.md)
- **Running it**: [operations](dev/10-operations-runbook.md), [monitoring](dev/09-monitoring-logging.md), [access log](dev/23-access-log.md), [speed and uptime](dev/12-performance-seo-and-uptime.md)
- **Your own brand**: [branding](dev/11-branding-and-white-label.md), [rebrand and fork](dev/26-rebrand-and-fork.md)

New here? Read the [feature guide](features.md), then the [architecture](dev/01-architecture-overview.md), then follow [install](install/01-prerequisites.md) from 01 to 09.

## Keeping this accurate

Update the matching file in the same pull request as the code. The lists in the API reference and the data model are written with `python manage.py write_reference`.
