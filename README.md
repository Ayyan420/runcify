# Runcify

An open-source platform for hosting other people's apps, the way a small cloud company would. Your customers sign up, connect a GitHub repository, pick a stack and a plan, and get a live production site and staging copies with automatic HTTPS, backups, logs, a web terminal, teams and billing. You run it on your own servers and put your own name on it.

Runs **Odoo (Community and Enterprise)**, **Node.js** (Next.js, NestJS, React, Vue, Angular, Nuxt, Express and more), **Django**, **Flask**, **FastAPI**, and **anything with a Dockerfile**.

- Django + DRF backend, Celery workers, React (Vite + TypeScript) web app.
- Built-in Docker deploy engine with Traefik for HTTPS. No other platform needed.
- A Django admin panel (Unfold theme) to run everything: customers, plans, servers, branding, money.
- Everything a customer sees (name, logo, colours, home page text, prices) is editable without code.
- MIT licensed. See [LICENSE](LICENSE).

> **Preview every screen without installing:** [open the static preview](https://htmlpreview.github.io/?https://github.com/Ayyan420/runcify/blob/main/docs/preview/index.html) (customer console, staff console, Django admin and public site, with next and previous buttons) · [picture tour](https://htmlpreview.github.io/?https://github.com/Ayyan420/runcify/blob/main/docs/index.html) · [feature guide](docs/features.md). The same pages are at https://ayyan420.github.io/runcify/preview/ .

> Status: complete. The deploy engine is tested on every push against a real Docker and a real Traefik (every stack, all five databases, backup and restore, certificates, switching versions without a dropped request). It has not yet run for paying customers, so do a trial install first. See [Known limits](#known-limits).

## About

Runcify is a self-hosted platform for running other people's apps. It exists so that a small team, an agency or an Odoo partner can offer "push to deploy" hosting under its own name without building the plumbing: deploys, HTTPS, backups, staging copies, billing, support and a staff console. It is free and open source (MIT). You own the servers, the data and the brand.

- Made and maintained by Ayyan Saddiqui. See [SUPPORT.md](SUPPORT.md) for how to reach the maintainer.
- Free to use, change and sell services on: [MIT licence](LICENSE). Every dependency is open source too: [THIRD-PARTY-LICENSES.md](THIRD-PARTY-LICENSES.md).
- Contributions are welcome: [CONTRIBUTING](#contributing) and the [code of conduct](CODE_OF_CONDUCT.md).

## What you get

For customers
- Git-push deploys from GitHub (a GitHub App, no keys to paste), with live build logs and one-click return to an earlier version or any commit.
- Production plus staging environments, and development branches. Staging is a copy of production data that cannot send e-mail to real customers until you allow it.
- Automatic daily backups, encrypted, with protected production restore (a code e-mailed to the owner).
- Custom domains with automatic HTTPS, logs, CPU/memory/disk charts, uptime checks and alerts.
- A terminal in the browser (and SSH) into the running app.
- Teams with seven roles (owner, manager, admin, developer, tester, billing, viewer), custom named roles, a role table on the Team tab, who may change staging, and GitHub repository access and collaborators.
- Sign up and log in with e-mail and password, an e-mail code, Google or GitHub.
- A Features tab that shows what is on for each project and why anything is off.
- Billing by card (Stripe) or bank transfer, invoices and receipts as PDFs, a free trial per plan. Change plan, or add memory, storage and staging, at any time.
- Restart, sleep and wake, move to another region, copy data between environments, import your own database, clone a project.
- Notifications in the console, by e-mail, and to Slack, Discord or a JSON address.
- Support tickets with star ratings, an inbox, e-mail preferences, two-factor sign-in, Google and GitHub sign-in.
- Odoo Enterprise: choose the edition per project; the Enterprise addons are added when the app is built.
- Quick jump (Ctrl/Cmd+K), collapsible sidebar, dark mode, cards or table view, works on a phone.

For operators
- One admin panel with search everywhere (Ctrl/Cmd+K). See the [admin guide](docs/admin/01-admin-panel-guide.md).
- Plans with sizing rules (staging as a percent of production, platform minimums), per-plan trial, sleep and region rules.
- Create cloud servers (Linode, Hetzner, AWS, Contabo) from the admin, take whole-server snapshots.
- Sell plans with a server of their own: it is bought by itself after the customer paid, and removed with the project (off until you switch it on).
- A staff console: customers, projects, money, servers, support inbox, broadcasts, audit log, sign in as a customer.
- Sell your own product as a stack: customers' code is added to your private source.
- Backups in several places at once: another server (SFTP), S3, Google Drive.
- DNS records created for you (Cloudflare or Hostinger), staff-written invoices with reminders, bank transfer approval.
- Hide a project's backups until the customer asks for access.
- Health checks for the platform itself: a job heartbeat page and `manage.py doctor`.
- One command to rename it all: `manage.py rebrand`.

## Screenshots

| | |
|---|---|
| ![Dashboard](docs/images/dashboard.png) | ![Create a project](docs/images/create-project.png) |
| ![Project overview](docs/images/project-overview.png) | ![Domains](docs/images/tab-domains.png) |
| ![Team](docs/images/tab-team.png) | ![Staff console](docs/images/operator-overview.png) |
| ![Admin home](docs/images/admin-home.png) | ![Find a setting](docs/images/admin-find-setting.png) |

Every screen, with what it does and how to set it up: [docs/features.md](docs/features.md).

## Quick start (development, about 5 minutes)

You need Docker, Python 3.12 and Node 20+.

```bash
git clone https://github.com/Ayyan420/runcify.git
cd runcify

docker compose -f docker-compose.dev.yml up -d        # PostgreSQL + Valkey

cd backend
python3.12 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env                                   # adjust ports if 5432/6379 are taken
python manage.py migrate
python manage.py setup_runcify --admin-email you@example.com   # plans, prices, a region, this machine as a server, an admin login
python manage.py runserver                             # API on :8000

# second terminal
cd backend && source .venv/bin/activate && celery -A runcify worker -B -l info

# third terminal
cd frontend && npm install && npm run dev              # web app on :5173
```

- Web app: http://localhost:5173
- Admin panel: http://localhost:8000/admin/ (sign in, then enter the 6-digit code; in development it is shown on the page)
- `DEPLOYMENT_ENGINE=fake` (the default in `.env.example`) simulates deploys so you can work on the UI. Set `docker` to deploy for real.

Full walkthrough: [docs/dev/02-local-dev-setup.md](docs/dev/02-local-dev-setup.md).

## Install on a server

You need one Linux server with Docker. A domain is best: add a wildcard DNS record (`*.apps.yourdomain.com`) pointing at the server and set it in the admin panel. Without a domain, runcify uses the server's IP and gives every app an address like `my-shop.203-0-113-7.sslip.io` (sslip.io answers every such name with the IP), so you can try it with no DNS setup. Certificates then come one by one over HTTP-01, so use a real domain for production.

```bash
git clone https://github.com/Ayyan420/runcify.git && cd runcify
./install.sh console.example.com you@example.com
```

That is the whole install: it makes the secrets, builds the images, starts everything behind HTTPS, creates the first plans and prints your admin login. Update later with `./update.sh`. Add `APPS_DOMAIN=apps.example.com` in front of it to give customer apps addresses under your own domain, and `SITE_DOMAIN=example.com` to put the public website on its own address.

Then:

1. Connect a GitHub App, so projects can be deployed: [secrets and integrations](docs/install/07-secrets-and-integrations.md).
2. Do the day-one list in the [admin guide](docs/admin/01-admin-panel-guide.md#things-worth-doing-on-day-one).
3. Deploy a test app before you invite anyone: [smoke test](docs/install/08-first-deployment-smoke-test.md).

`docker compose -f docker-compose.prod.yml exec celery-worker python manage.py doctor` says what is still missing. The numbered guides in [docs/install](docs/install/) explain each part, for a setup of your own.

## Configure and customize

| I want to... | Read |
|---|---|
| Understand every admin section | [Admin panel guide](docs/admin/01-admin-panel-guide.md) |
| Set environment variables | [Configuration reference](docs/admin/02-configuration-reference.md) |
| Add stacks, presets, custom Dockerfiles, Odoo Enterprise | [Stacks, presets and Dockerfiles](docs/admin/03-stacks-presets-and-dockerfiles.md) |
| Set plans, prices, staging sizes, trials | [Plans, pricing and sizing](docs/admin/04-plans-pricing-and-sizing.md) |
| Change colours, logo, text, theme | [Customizing the look](docs/admin/05-customizing-theme-and-ui.md) |
| Run it under my own name | [Rebrand and fork](docs/dev/26-rebrand-and-fork.md) |
| Sell plans with a server of their own | [Servers bought automatically](docs/dev/22-cloud-provisioning.md#servers-that-are-bought-automatically) |
| Know what is protected and what is not | [Security model](docs/dev/08-security-model.md) |
| Keep it running, update it, fix it | [Operations runbook](docs/dev/10-operations-runbook.md) |
| Create cloud servers and snapshots | [Cloud provisioning](docs/dev/22-cloud-provisioning.md) |
| Set up DNS and team access | [DNS and team access](docs/dev/25-dns-and-team-access.md) |
| Understand the code | [Architecture](docs/dev/01-architecture-overview.md), [data model](docs/dev/03-data-model.md), [API](docs/dev/04-api-reference.md) |
| Help my customers | [User guides](docs/user/) |

All documentation is indexed in [docs/README.md](docs/README.md).

## How it fits together

```
 Browser ─▶ React app ─▶ Django API ─▶ PostgreSQL
                              │
                       Celery workers ─▶ Docker engine ─▶ Traefik ─▶ customers' apps
                              │                 │
                          Valkey          your servers (SSH + Docker)
```

- `backend/` Django project: `accounts`, `projects`, `environments`, `deployment_engine`, `billing`, `branding`, `infrastructure`, `notifications`, `support`, `github_integration`, `audit`.
- `frontend/` React app: `src/pages`, `src/components`, `src/api`.
- `docs/` guides. `monitoring/` Prometheus and Alertmanager config. `docker-compose.*.yml` for development, production and monitoring.

## Testing

```bash
cd backend && source .venv/bin/activate
DEPLOYMENT_ENGINE=fake python manage.py test --noinput --parallel auto      # about 760 tests, one or two minutes
RUNCIFY_LIVE_DOCKER=1 python manage.py test deployment_engine.test_docker_live   # real deploys on this machine's Docker, about 10 minutes
cd ../frontend && npx tsc -b && npm run build               # type check and production build
```

## Known limits

Honest list, so nobody is surprised:
- Tested for real: the installer and the production stack, deploys of every stack (Odoo 17, 18 and 19 with an own module), all five databases, backups, restores, staging copies, certificates you upload, custom domains, the browser terminal, and a second server over SSH.
- Covered by mock tests only, because they need a real account: creating servers at Linode, Hetzner, AWS and Contabo, DNS providers, Google Drive, GitHub App, organizations and team sync, card payments, e-mail delivery, certificates from Let's Encrypt, and the Odoo Enterprise addons. Try the ones you need before you rely on them.
- Not built: automatic failover between regions, a different price per region, restoring a whole-server snapshot automatically (restore at your provider).
- Cloud provisioning is off unless you set `ALLOW_CLOUD_PROVISIONING=True`. Buying servers for customers automatically needs one more switch in the admin.
- Containers share the kernel of their server. Read the [security model](docs/dev/08-security-model.md) before you let strangers sign up.
- Odoo Enterprise needs your own Odoo licence and a private addons repository. Ask Odoo whether you may host it for customers.

## Contributing

Small pull requests with a test are the best kind. Read [CONTRIBUTING.md](CONTRIBUTING.md) and the [code of conduct](CODE_OF_CONDUCT.md). Found a security problem? Read [SECURITY.md](SECURITY.md) and report it privately.

## Support and maintainer

- Bugs and feature requests: [GitHub Issues](https://github.com/Ayyan420/runcify/issues).
- Questions and help: see [SUPPORT.md](SUPPORT.md).
- Maintainer: Ayyan Saddiqui · [GitHub @Ayyan420](https://github.com/Ayyan420) · [LinkedIn](https://www.linkedin.com/in/ayyan-saddiqui-211547204/)

## Licence

MIT. Copyright (c) 2026 Ayyan Saddiqui. You may use, copy, change, sell and host it, commercially or not, as long as the licence text stays. The licences of everything it is built on are in [THIRD-PARTY-LICENSES.md](THIRD-PARTY-LICENSES.md).
