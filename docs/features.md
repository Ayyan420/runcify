# Feature guide

Every part of Runcify, what it does, where you find it and how to set it up. Pictures come from a development install with test data.

Contents: [Public site](#public-site) · [Customer console](#customer-console) · [Project tabs](#project-tabs) · [Teams and roles](#teams-and-roles) · [Billing](#billing-and-invoices) · [Staff console](#staff-console) · [Django admin](#django-admin) · [Platform behaviour](#platform-behaviour)

---

## Public site

![Home page](images/home.png)

The home page is generated from settings, not code. Name, logo, colours, headline, plan cards, FAQ, footer links, team and contact text, and search-engine data are all fields in the admin panel (Branding). Run `manage.py rebrand` to rename the whole product in one go.

![Help centre](images/help.png)

The help centre has searchable topics for customers. Add or edit topics in the admin under Branding. Sign in and sign up offer three ways in: e-mail and password (or a 6-digit code sent by e-mail, with no password), Google, and GitHub. The Google and GitHub buttons appear on both pages only when their keys are set:

- Google: set `GOOGLE_OAUTH_CLIENT_ID` in `.env`.
- GitHub: set `GITHUB_APP_CLIENT_ID` and `GITHUB_APP_CLIENT_SECRET` (the same GitHub App used for deploys; set its callback URL to `https://your-site/auth/github/callback`).

Two-factor codes are asked for after any of them when the account has it on.

Set up: [Customizing the look](admin/05-customizing-theme-and-ui.md), [Rebrand and fork](dev/26-rebrand-and-fork.md).

---

## Customer console

### Projects (dashboard)

![Dashboard](images/dashboard.png)

All of a person's projects as cards or a table, with a search box, monthly spend, how many projects are on trial, and an activity feed (payments, invoices, deploy failures). Press Ctrl or Cmd + K anywhere to jump to a project or page. The sidebar collapses with Ctrl or Cmd + B.

### Create a project

![Create project](images/create-project.png)

1. Name the project and pick a stack: Node.js, Odoo, Django, FastAPI, Flask or Dockerfile.
2. Choose a version or framework preset (Next.js, NestJS, React, Vue, Angular, Nuxt, SvelteKit, Express for Node). A preset fills the install, build and start commands; you can edit them.
3. Choose a database (PostgreSQL, MySQL, MariaDB, MongoDB, Redis and more, depending on the stack).
4. Connect a GitHub repository, or create a new one.
5. For Odoo, choose Community or Enterprise. The options for addons paths, filestore and update policy are folded away under Advanced; the defaults are fine.
6. Choose a region, plan and how many staging environments. The right side shows the price and what happens next.

Each stack shows only the settings that make sense for it. Pick what the platform offers under Admin, Stacks.

### Account, support and help

![Account settings](images/account.png)

Profile, password, two-factor, connected sign-ins, e-mail preferences (which events send an e-mail), and a list of known devices. A new device sign-in sends an e-mail.

![Support](images/support.png)

Support tickets with a category, replies, and a star rating when it is solved. Staff answer from the staff console or the admin.

---

## Project tabs

A project has production, staging and development environments. Switch between them with the bar at the top. Each tab starts with a short note explaining what it is for.

![Overview](images/project-overview.png)

**Overview.** Status, address, region, last deployment, quick actions (Redeploy, read the logs, open a shell). Staging can be kept awake so it never sleeps. You can switch the branch an environment follows.

![Deployments](images/tab-deployments.png)

**Deployments.** The history of builds with commit, message, status and who started it. Search it or filter by status. **Deploy a commit** builds any commit of the branch. **Go back to this** makes an earlier version live again, without a build when its image is still there. Only the code goes back; the database stays as it is.

![Domains](images/tab-domains.png)

**Domains.** Every environment gets a free address made from the project name (`my-shop`, `my-shop-staging`). The word at the end of a staging address is yours to choose (for example `uat`). To use your own domain, add it, create the DNS record shown (CNAME for a sub-domain, A record for the root domain) and press Verify DNS. The platform checks the real DNS before sending any traffic and issues the HTTPS certificate on its own.

**Variables** (on the Settings tab). Environment variables and secrets per environment. Secrets are write-only after saving. A warning shows when a staging value equals a production credential.

![Backups](images/tab-backups.png)

**Backups.** Automatic daily backups (encrypted), manual backups, download, and restore. Restoring to production needs a one-time code sent by e-mail to the owner and a typed confirmation. You can copy production data into staging (for Odoo, e-mail, payments and scheduled jobs are switched off on the copy) and import your own database file. An import from another Odoo version or edition is refused, because Odoo could not start on it. Operators can hide a project's backups until the customer asks for access.

![Monitor](images/tab-monitor.png)

**Monitor.** CPU, memory, disk and request charts over the last 14 days, uptime checks and alert rules. Needs Prometheus (see [monitoring setup](install/06-monitoring-stack-setup.md)); without it the tab says so in plain words.

![Logs](images/tab-logs.png)

**Logs.** Live output of the running container.

**Shell.** A terminal in the browser into the running container, and over SSH. Production terminals are limited by role and the owner is told when one is opened.

![Team](images/tab-team.png)

**Team.** Invite people by e-mail with a role, optionally add them to the GitHub repository, and see what each role may do. See [Teams and roles](#teams-and-roles).

![Settings](images/tab-settings.png)

**Settings.** Project name, stack version, repository and token, deploy-on-push webhook, region move, clone, Odoo Enterprise source, and the danger zone (delete). Only the Owner can change the repository, region, Enterprise source and delete the project.

![Features](images/tab-features.png)

**Features.** A list of what is switched on for this project, based on its stack, plan and your role. Anything that is off tells you why (for example "Your role has no terminal" or "You are using all the staging environments your plan includes").

---

## Teams and roles

| Role | In one line |
|---|---|
| Owner | Everything, including money, production data and deleting the project |
| Manager | A co-owner with less: runs the project, billing and team. Never touches production data, repository settings or deletion |
| Admin | Runs the project day to day: deploys, domains, variables, team, backups |
| Developer | Ships code: deploy and terminal on staging and development, variables there |
| Tester | Sees status, deployments, logs and metrics |
| Billing | Sees the project and its billing, plus logs |
| Viewer | Read only |

The Team tab shows the full table of what each role can do. The Owner can also limit who may change staging and development environments (Staging access), define custom named roles, and see the repository's GitHub collaborators (a separate list: being on GitHub does not give console access and the other way round). The permission lists live in one file, `backend/projects/roles.py`, which the screens and the checks both read.

---

## Billing and invoices

![Billing](images/billing.png)

Each project has its own subscription and trial. Pay by card (Stripe) or bank transfer (the customer uploads a receipt, staff approve it). Add RAM, storage or staging environments on top of the plan; RAM applies to the running app straight away. A plan change is refused when the project uses more than the smaller plan allows.

![Invoices](images/invoices.png)

Invoices and receipts are PDFs. Staff can write their own invoices with attachments and send payment reminders. The trial and grace rules are set in the admin ([Plans, pricing and sizing](admin/04-plans-pricing-and-sizing.md)).

---

## Staff console

Staff (accounts with the staff flag) get an **Admin** entry in the web app. It shows what is happening and lets staff act on it.

![Operator overview](images/operator-overview.png)

**Overview.** Users, projects, running apps, monthly recurring income, servers, failed payments, receipts waiting for approval, and a System health list that says what to fix (debug mode, encryption key, e-mail not set up).

![Infrastructure](images/operator-infrastructure.png)

**Infrastructure.** Regions, cloud accounts, backup storages, DNS (test, sync, list of records), and charts of customer apps and of each whole server.

![Users](images/operator-users.png)

**Users and Projects.** Click a row to open a panel with its details. Staff can start, stop and redeploy an environment, extend a trial, view as the customer (impersonate), activate or deactivate users and override a project's version.

![Billing and invoices](images/operator-billing.png)

**Billing, Invoices, Payments, Backup requests.** Approve or reject bank transfers, grant or decline backup access requests, create invoices and export CSV.

![Servers](images/operator-servers.png)

**Servers.** Capacity and apps per server. **Drain** stops new projects from being placed there, **Clean** removes unused images, and the region can be changed.

![Support inbox](images/operator-support-inbox.png)

**Support inbox, Contact messages, Notifications, Audit log, Platform logs.** Answer tickets and messages from the website, read the platform's own logs, send a message to a chosen audience (everyone, one plan, one stack, one customer) with a log of what was sent, and read the audit trail of important actions.

![System setup](images/operator-system-setup.png)

**System setup.** A checklist of what is configured and what is missing, with links to the right admin page.

---

## Django admin

![Admin home](images/admin-home.png)

The Django admin (`/admin/`) is where everything is configured. Staff sign in with a password and a 6-digit code sent by e-mail (in development it is shown on the page). Every list has search and filters by default.

![Dedicated servers](images/admin-dedicated-servers.png)

**Dedicated servers.** Switch on that a plan with its own server buys one after the payment, set the most servers allowed, and read what is still missing.

![Find a setting](images/admin-find-setting.png)

**Find a setting** is a search across all settings. Type "e-mail", "backup storage" or "trial days" and it points at the page.

![Plans](images/admin-plans.png)

Plans, prices, sizing and regions, stacks and versions, backup storage and retention, payment providers, e-mail, branding, SEO, footer links and team text, cloud accounts and servers, and the audit log. Read the [admin panel guide](admin/01-admin-panel-guide.md) and the [configuration reference](admin/02-configuration-reference.md).

---

## Newer additions

| Where | What |
|---|---|
| Project, Overview | **Restart** starts the app again with the current variables and domains, without a build |
| Project, Overview | A staging or development environment cannot reach mail servers, so a copy never writes to real customers. **Let it send real e-mail** allows it. The app also sees `RUNCIFY_SAFE_MODE=1` |
| Project, Domains | The date each certificate is valid until, with a warning before it ends |
| Project, Monitor | Alerts on disk use and slow answers |
| Clone | Choose a backup to fill the copy with, and another version |
| Create a project | The new repository can go into a GitHub organization. A plan without a trial waits for its first payment, then starts by itself |
| Admin panel, Own-source stacks | Sell your own product: the platform builds your repository and adds each customer's code to it |
| Admin panel, Backup storages | Any number of extra places for backups: another server (SFTP), S3, Google Drive, a folder |
| Project, Settings | **Region** moves the project to another region with its data. **Copy data** fills a staging or development environment from another one, after a safety backup |
| Project, Settings, Project runtime | **Worker command** and **Scheduler command** run next to the app, for example `celery -A shop worker` |
| Project, Backups | **Download** gives a zip with `dump.sql` and the app's files. An Odoo backup has the layout Odoo itself uses |
| Project, Team | Slack, Discord or JSON alerts |
| Your settings | Name and profile picture |
| Admin, Servers | Switch a cloud server off and on. It refuses while customers' apps run there, unless you confirm |
| Admin panel, Help articles | Your own pages under Help |
| Create a project | A plan with its own server: the server is ordered after the first payment, the page shows that it is being prepared, and the project starts by itself. See [cloud provisioning](dev/22-cloud-provisioning.md#servers-that-are-bought-automatically) |
| Billing | Pay again after a subscription ended, change from bank transfer to card, and pay an invoice staff wrote by card |
| Staff console, Users | Delete an account. It says what is in the way when it cannot be deleted |
| Sign-in | Customers confirm their e-mail address before they create a project (as soon as sending e-mail is set up) |
| Admin panel, Page SEO | Title and description for each public page, or hide one from search engines |

## Platform behaviour

- **Deploy engine.** A Docker engine over SSH with Traefik for routing and HTTPS. A fake engine simulates deploys for development. See [Docker engine](dev/21-docker-engine.md).
- **No domain yet?** With no real domain set, addresses use the server's IP through sslip.io, for example `my-shop.203-0-113-7.sslip.io`. Good for a trial; use a real domain for production.
- **Staging refresh.** Staging is a copy of production data with outgoing mail and scheduled jobs off. See [staging refresh](dev/20-staging-refresh.md).
- **Sleep and wake.** Idle staging environments sleep after a number of hours set per plan, and wake on the next visit. See [wake on visit](dev/24-wake-on-visit.md).
- **Backups.** Encrypted with AES-GCM using `FIELD_ENCRYPTION_KEY`. Back that key up: without it, backups cannot be read.
- **Cloud servers.** Create Linode, Hetzner, AWS or Contabo servers from the admin, and take snapshots. See [cloud provisioning](dev/22-cloud-provisioning.md).
- **Kept apart.** Each environment has its own network and database, and an app cannot open connections to the apps of other customers.
- **Security.** Two-factor sign-in, staff code on every admin login, secrets encrypted in the database, restricted shell, audit log. See [security model](dev/08-security-model.md).

Not yet proven with real accounts: cloud provisioning, DNS providers, GitHub App and team sync, e-mail delivery, card payments and the Enterprise addons build. They are covered by tests with mocks. Everything else runs for real in CI. Do a trial install first.
