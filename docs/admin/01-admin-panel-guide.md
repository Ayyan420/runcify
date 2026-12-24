# Admin panel guide

The admin panel is the Django admin with the Unfold theme, at `/admin/`. It is where an operator runs the platform: customers, money, servers, branding and every setting. Everything is searchable: press Ctrl+K (or Cmd+K) for the search box, or use the search field on any list. Staff sign in with a password and a 6-digit code (see [Staff sign-in codes](#staff-sign-in-codes)).

The first page is a dashboard with live numbers (active projects, revenue, server capacity, subscriptions needing attention) and a "Finish setting up" checklist that disappears once everything is ticked.

## Two places for staff

- **The Admin area in the web app** (sidebar, "Admin", shown to staff only): the everyday console. Every action is recorded in the audit log.
  - Overview: users, projects, running apps, monthly recurring revenue, servers, payment failures, receipts to approve, deletions, and the system health panel.
  - Users: search, then **Open** a person for their projects, memberships, two-factor status, browsers and open tickets. Sign in as them (recorded; never for staff accounts) or turn the account on or off (never yourself or a superuser). **Delete account** works only for an account without projects, payment records or invoices; it says why otherwise.
  - Projects: filter by paid, trial, payment failed or stopped, then **Manage** for Environments (address, server, last deploy, **Start / Redeploy / Stop**), Billing (plan, status, **extend the trial**), Team and region, Backups and Activity, plus **Open as owner**.
  - Billing, Servers (promised against installed), Audit log.
  - Payments: bank transfers waiting, with the receipt, **Approve** or **Reject** (with the reason the customer reads).
  - Notifications: send a message to every customer's bell and inbox.
  - System setup: a link to the admin panel.
- **The admin panel** (this guide): where everything is changed.

## Find a setting

The admin home has a "Find a setting" box. Type what you want to change in plain words (for example `logo`, `backup storage`, `trial days`, `team photo`, `bank details`) and it opens the right page. Ctrl/Cmd+K searches every model and record instead. To make your own settings findable, add a line to `backend/core/setup_guide.py`.

## System health

The admin home and the web app's Admin area show a "System health" list: debug mode, signing and encryption keys, outgoing email, brand and legal text, the free-address domain, plans, regions, servers, payment methods, backup storage, the GitHub App, the deploy engine, and scheduled jobs. Each problem says what is wrong and how to fix it. "Show the passing checks" lists what is fine.

## Sidebar, section by section

### Accounts and access
- **Users** — every account. Search by email. Actions: impersonate (sign in as the customer to help them), deactivate. Staff and superuser flags live here.
- **SSH public keys** — keys customers added for the SSH shell.
- **Groups** — Django permission groups, for giving staff narrower rights than a superuser.
- **Workspaces** — one per customer account; owner and projects.

### Projects and environments
- **Projects** — every project with stack, version and edition (Community or Enterprise). Open one to see its runtime settings and GitHub link. "Backups open" hides a project's backups from its whole team until they ask for access.
- **Project members and invitations** — who is on which project, with their role (owner, admin, developer, tester, billing viewer) and GitHub username if they were added to the repository.
- **Custom roles** — named roles customers built on a built-in role (for example "Contractor", no production access).
- **Environments** — production, staging and development environments, their status, branch, server and database.
- **Deployments** — every build with its commit, status and log. Use it to see why a deploy failed.
- **Domains** — platform addresses and customer domains with SSL status.
- **Secrets** — environment variable names only. Values are encrypted and never shown.
- **Backups** — every backup record. Download is blocked here on purpose; restores go through the customer flow with its confirmation code.
- **Backup access grants / requests** — when you hide a project's backups, customers ask for access from the Backups tab; answer here. "Give all backups 30 days" is a one-click action.

### Billing
- **Plans** — what a customer can buy. See [Plans, pricing and sizing](04-plans-pricing-and-sizing.md).
- **Pricing rules** — the price per CPU core, GB of RAM, GB of storage, Odoo worker and extra staging. "Recalculate price" on Plans turns rules into plan prices.
- **Subscriptions** — one per project: status, trial end, billing period, provider.
- **Invoices** — read-only invoices from the card provider's webhooks.
- **Invoices from us** — invoices you write yourself (training, setup). Add lines, save: the total and number (`CINV-YYYYMMDD-NNN`) are worked out, the customer is e-mailed the PDF, reminded 3 days before the due date and 1, 7, 14 and 30 days after. Mark paid sends a receipt PDF.
- **Bank transfer methods and payments** — your bank details and the transfers customers report. Approve or reject; the customer is told.

### Infrastructure
- **Servers** — the machines apps run on, with free RAM/disk and a Monitor page. The action "Take a whole-server snapshot" works on cloud-provisioned servers.
- **Server requests (cloud)** — ask for a new Linode, Hetzner, AWS or Contabo server; a worker creates it, installs Docker and registers it. Off unless `ALLOW_CLOUD_PROVISIONING=True`.
- **Backup storages** — extra places that get a copy of every backup: another server (SFTP), S3-compatible storage, Google Drive or a folder. Add one, save, then run its "Test" action. For SFTP the first good test remembers the other server's key, and a different server is refused after that. To keep the main copy there too, choose it as "Main backup storage" in Platform configuration.
- **Server snapshots** — whole-machine images at the provider. "Check progress" and "Delete at the provider".
- **Cloud provider accounts** — which provider and which environment variable holds its token.
- **Deployment regions** — the places customers can choose, with a price adjustment per month.
- **Integration credentials** — encrypted tokens (S3-compatible storage, Google Drive and others).
- **DNS provider and DNS records** — Cloudflare or Hostinger. When enabled, the platform creates and removes address records for projects on their own server. Use "Test connection".
- **Odoo Enterprise source** — where Enterprise addons come from. See [Stacks, presets and Dockerfiles](03-stacks-presets-and-dockerfiles.md#odoo-enterprise).

### Integrations
- **GitHub installations** — which repositories are connected.

### Branding and platform
- **Platform configuration** — global switches: currency, trial days, staging sleep, backup storage, payment providers, sizing minimums, disk reserve. Also here: how many trials one customer may have, when unpaid projects stop and are removed, reminder days, the largest upload, when a busy server is reported, and when quiet tickets close.
- **Brand configuration** — product name, logo, favicon, colour, support e-mail, default site domain, home page headline and SEO texts. Google Analytics, Tag Manager and Meta pixel ids go here too: they load on the public pages only, after the visitor agrees. For Google Search Console choose the HTML file check and enter the file's name; for Bing enter the code in its XML file.
- **Email configuration** — SMTP, Gmail or Microsoft sending. Without it, codes and notices are printed to the server console.
- **Stack configuration** — which stacks and versions customers can pick, and their default database.
- **Own-source stacks** — stacks built from your own repository. See [Stacks, presets and Dockerfiles](03-stacks-presets-and-dockerfiles.md#a-stack-from-your-own-source-code).
- **Database options** — PostgreSQL, MySQL, MariaDB, MongoDB, Valkey, MinIO.
- **Social links, Team members, Home page FAQ, feature cards, comparison table** — all the public home page content.
- **Contact messages** — messages from the home page contact form.
- **Support tickets** — customer tickets; reply from here. Customers rate a ticket when it closes.
- **Platform backups** — backups of the platform's own database.

### Notifications and audit
- **Notifications** — what customers see in their bell and inbox. "Send to everyone" broadcasts an announcement.
- **Audit events** — who did what, when and from where (deploys, restores, deletions, role changes).
- **E-mail log** — every e-mail the platform sent or tried to send, with the outcome (bodies are not stored).
- **Job heartbeats** — when each scheduled job last ran. "Late" means the scheduler (celery beat) or the worker stopped.
- **Uptime checks, metric samples, request and route stats, known devices** — read-only records the platform writes (probes of customer sites, recorded resource use, traffic, and the browsers people signed in from). Look and search, never edit.

## Staff sign-in codes

Every staff sign-in needs a code e-mailed to the staff member. With no e-mail set up:
- In development (`DEBUG=True`) the code is shown on the page and printed in the server console.
- On a real server run `python manage.py staff_code you@example.com` to print a fresh code, then set up e-mail under **Email configuration**.

## Things worth doing on day one
1. **Brand configuration**: name, logo, colour, support e-mail, default domain.
2. **Email configuration**, then `python manage.py send_test_email you@example.com`.
3. **Plans**: review prices, press "Recalculate price".
4. **Payments**: a bank-transfer method, or card keys in the environment.
5. **Backups**: point backups at S3-compatible storage (a local folder is lost with the server). Platform configuration, Backup storage.
6. **Legal pages**: write your Terms and Privacy Policy under Pages.
7. Run `python manage.py doctor` and fix what it flags.
