# Runcify

An open-source platform for hosting other people's apps, the way a small cloud company would. Your customers sign up, connect a GitHub repository, pick a stack and a plan, and get a live production site and staging copies with automatic HTTPS, backups, logs, a web terminal, teams and billing. You run it on your own servers and put your own name on it.

Runs **Odoo (Community and Enterprise)**, **Node.js** (Next.js, NestJS, React, Vue, Angular, Nuxt, Express and more), **Django**, **Flask**, **FastAPI**, and **anything with a Dockerfile**.

- Django + DRF backend, Celery workers, React (Vite + TypeScript) web app.
- Built-in Docker deploy engine with Traefik for HTTPS. No other platform needed.
- A Django admin panel (Unfold theme) to run everything: customers, plans, servers, branding, money.
- Everything a customer sees (name, logo, colours, home page text, prices) is editable without code.
- MIT licensed. See [LICENSE](LICENSE).

> **Preview every screen without installing:** [open the static preview](https://htmlpreview.github.io/?https://github.com/Ayyan420/runcify/blob/main/docs/preview/index.html) (customer console, staff console, Django admin and public site, with next and previous buttons) · [picture tour](https://htmlpreview.github.io/?https://github.com/Ayyan420/runcify/blob/main/docs/index.html) · [feature guide](docs/features.md). Once GitHub Pages is switched on the same pages live at https://ayyan420.github.io/runcify/preview/ .

> Status: complete and tested on a development machine (about 500 automated tests, plus browser checks on desktop and phone). It has not yet been run on a production server by the maintainer, so do a trial install before you take customers. See [Known limits](#known-limits).

## About

Runcify is a self-hosted platform for running other people's apps. It exists so that a small team, an agency or an Odoo partner can offer "push to deploy" hosting under its own name without building the plumbing: deploys, HTTPS, backups, staging copies, billing, support and a staff console. It is free and open source (MIT). You own the servers, the data and the brand.

- Made and maintained by Ayyan Saddiqui. See [SUPPORT.md](SUPPORT.md) for how to reach the maintainer.
- Free to use, change and sell services on: [MIT licence](LICENSE). Every dependency is open source too: [THIRD-PARTY-LICENSES.md](THIRD-PARTY-LICENSES.md).
- Contributions are welcome: [CONTRIBUTING](#contributing) and the [code of conduct](CODE_OF_CONDUCT.md).

## What you get

For customers
- Git-push deploys from GitHub (a GitHub App, no keys to paste), with live build logs and one-click rollback.
- Production plus staging environments, and development branches. Staging is a copy of production data with emails and scheduled jobs switched off.
- Automatic daily backups, encrypted, with protected production restore (a code e-mailed to the owner).
- Custom domains with automatic HTTPS, logs, CPU/memory/disk charts, uptime checks and alerts.
- A terminal in the browser (and SSH) into the running app.
- Teams with seven roles (owner, manager, admin, developer, tester, billing, viewer), custom named roles, a role table on the Team tab, who may change staging, and GitHub repository access and collaborators.
- Sign up and log in with e-mail and password, an e-mail code, Google or GitHub.
- A Features tab that shows what is on for each project and why anything is off.
- Billing by card (Stripe) or bank transfer, invoices and receipts as PDFs, a free trial per plan.
- Support tickets with star ratings, an inbox, e-mail preferences, two-factor sign-in, Google and GitHub sign-in.
- Odoo Enterprise: choose the edition per project; the Enterprise addons are added when the app is built.
- Quick jump (Ctrl/Cmd+K), collapsible sidebar, dark mode, cards or table view, works on a phone.

For operators
- One admin panel with search everywhere (Ctrl/Cmd+K). See the [admin guide](docs/admin/01-admin-panel-guide.md).
- Plans with sizing rules (staging as a percent of production, platform minimums), per-plan trial, sleep and region rules.
- Create cloud servers (Linode, Hetzner, AWS) from the admin, take whole-server snapshots.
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

1. Follow the numbered guides in [docs/install](docs/install/), in order: prerequisites, server setup, Traefik and HTTPS, the deploy engine, the app, monitoring, secrets and integrations, a first smoke test.
2. Copy `backend/.env.example` to `.env`, set `DJANGO_SECRET_KEY`, `FIELD_ENCRYPTION_KEY` (back it up), `DEBUG=False`, `DEPLOYMENT_ENGINE=docker`, your domains and your GitHub App. The full list is in the [configuration reference](docs/admin/02-configuration-reference.md).
3. Start the stack: `docker compose -f docker-compose.prod.yml up -d`.
4. Run `python manage.py setup_runcify --admin-email you@example.com`, then `python manage.py doctor` and fix what it flags.
5. Open the admin panel and do the day-one list in the [admin guide](docs/admin/01-admin-panel-guide.md#things-worth-doing-on-day-one).

## Configure and customize

| I want to... | Read |
|---|---|
| Understand every admin section | [Admin panel guide](docs/admin/01-admin-panel-guide.md) |
| Set environment variables | [Configuration reference](docs/admin/02-configuration-reference.md) |
| Add stacks, presets, custom Dockerfiles, Odoo Enterprise | [Stacks, presets and Dockerfiles](docs/admin/03-stacks-presets-and-dockerfiles.md) |
| Set plans, prices, staging sizes, trials | [Plans, pricing and sizing](docs/admin/04-plans-pricing-and-sizing.md) |
| Change colours, logo, text, theme | [Customizing the look](docs/admin/05-customizing-theme-and-ui.md) |
| Run it under my own name | [Rebrand and fork](docs/dev/26-rebrand-and-fork.md) |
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
DEPLOYMENT_ENGINE=fake python manage.py test --noinput      # about 500 tests, 10 to 20 minutes
cd ../frontend && npx tsc -b && npm run build               # type check and production build
```

## Known limits

Honest list, so nobody is surprised:
- It has been built and tested on a development machine. Everything that needs a real account or server (cloud provisioning on Linode, Hetzner and AWS, DNS providers, GitHub team sync, real e-mail, wildcard HTTPS through Traefik, the Enterprise addons build, the browser shell behind a proxy) is covered by mock tests only. Do a trial install first.
- Not built: automatic failover between regions, a different price per region, restoring a whole-server snapshot automatically (restore at your provider).
- Cloud provisioning is off unless you set `ALLOW_CLOUD_PROVISIONING=True`.
- Odoo Enterprise needs your own Odoo licence and a private addons repository. Ask Odoo whether you may host it for customers.

## Contributing

Small pull requests with a test are the best kind. Read [CONTRIBUTING.md](CONTRIBUTING.md) and the [code of conduct](CODE_OF_CONDUCT.md). Found a security problem? Read [SECURITY.md](SECURITY.md) and report it privately.

## Support and maintainer

- Bugs and feature requests: [GitHub Issues](https://github.com/Ayyan420/runcify/issues).
- Questions and help: see [SUPPORT.md](SUPPORT.md).
- Maintainer: Ayyan Saddiqui · [GitHub @Ayyan420](https://github.com/Ayyan420) · [LinkedIn](https://www.linkedin.com/in/ayyan-saddiqui-211547204/)

## Licence

MIT. Copyright (c) 2026 Ayyan Siddiqui. You may use, copy, change, sell and host it, commercially or not, as long as the licence text stays. The licences of everything it is built on are in [THIRD-PARTY-LICENSES.md](THIRD-PARTY-LICENSES.md).
