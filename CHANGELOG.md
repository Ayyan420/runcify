# Changelog

## Unreleased

### Security

Update if you connected a GitHub App. After the update, everyone signs in again once, and customers press **Connect GitHub** once more before they create a new project. Existing projects keep deploying.

- A signed-in customer could use another customer's GitHub installation by sending its id, and so deploy their private code. GitHub now confirms, per person, which installations and repositories they may use.
- In a company account, a customer sees only the repositories they can open themselves, not all that the App can reach.
- A new password ends all other sessions. An address registered by someone else is taken back when its owner signs in.
- Google sign-in requires an address that Google has verified.
- Staff signed in as a customer cannot download backups. Exported invoices cannot carry spreadsheet formulas.
- The address in the sign-in log can no longer be made up by the visitor. **Behind Cloudflare (orange cloud), set `BEHIND_CLOUDFLARE=True`.**
- Guesses of an e-mailed code sent at the same moment all count towards the limit.
- Django, Django REST framework, PyJWT, urllib3, certifi, sqlparse, React Router and Vite updated for known security problems.

### Added

- Customers confirm their e-mail address before they can create a project, with a "Send it again" button. Works once e-mail sending is set up; switch it off in Admin, Platform configuration.
- A plan can be for staff only, and a plan can have its own price in a region (Admin, Plans).

- The [API reference](docs/dev/04-api-reference.md) lists every address and the [data model](docs/dev/03-data-model.md) every table. Both are written from the code (`manage.py write_reference`), and a test keeps them right. The customer guides and the technical guides are rewritten to match what the platform does.
- A plan with its own server can buy that server by itself at Linode, Hetzner, AWS or Contabo after the customer paid, and remove it with the project. Off by default. See [cloud provisioning](docs/dev/22-cloud-provisioning.md#servers-that-are-bought-automatically).
- Customers can pay an invoice written by staff by card, on the Invoices page.
- Staff can delete an account that has no projects, payment records or invoices.
- When GitHub refuses, the message says why and what to do.

### Fixed

- Previews of a shared link show your own title, text and picture. Before, they always said Runcify and had no picture.
- Billing. **Check your prices before you update: customers now pay what the create page always showed.**
  - The surcharge of a region was shown but never charged.
  - Bank transfers left out add-ons.
  - Add-ons on a card were charged for the first period only, and at the monthly price for people who pay yearly.
  - Renewals and failed cards were not noticed with Stripe's message format of March 2025 and later.
  - A refused card for an add-on could be collected later although the add-on was not given.
- Card payments. **If you take cards, look in your Stripe dashboard for subscriptions of projects that were deleted.** The nightly job now ends the ones it finds.
  - Deleting a project did not end its card subscription, so the card was still charged.
  - When a card subscription ended, the apps kept running unpaid. They now stop, the data is kept, and paying again starts them.
  - Paying again after a failed card left the old subscription running next to the new one.
  - A payment message that failed half way was skipped as a duplicate when Stripe sent it again.
  - Somebody who had paid by bank transfer could not change to card.
  - After a card subscription ended, the project had no way to pay again: no notice, not in Billing, and no bank transfer.
  - A payment made just after its project was deleted started a subscription. It is now cancelled and staff are told to refund it.
- Security: an app could open connections to the apps of other customers on the same server, and to the platform, over the network of the web proxy. That is refused now. Databases were never reachable. Running apps get the rule within five minutes after the update.
- A server could hold only about 30 environments, because Docker ran out of address ranges for their networks.
- An app on an additional server could not be opened, because nothing there received its visitors. New cloud servers now get the web proxy. **For servers you added earlier without one: Admin, Servers, "Install or repair the web proxy".**
- A customer on a free trial who paid for a bigger plan got its limits only at the next deploy.
- Deleting a project in the admin panel left its apps running. Projects are deleted in the Console only.
- The home page showed made-up prices when no plan was public. Now the pricing section and its links are hidden, and the yearly saving is worked out from your plans.
- A customer on a private or retired plan can change between monthly and yearly payment.
- Signing up no longer fails when the mail server is down.
- A push deploys every project that uses the repository (a clone was never updated), and a push without a commit message no longer fails.

### Runs on a real server

The platform was installed with the new `./install.sh` behind its own Traefik and used as a customer and as staff. What that turned up is fixed, and `deployment_engine/test_docker_live.py` keeps checking it in CI with real deploys.

- One-command install and update, with HTTPS certificates for the console, every app and customers' own domains, and no DNS account needed.
- The API has no Docker access: short calls and long work run in the workers. Restores, imports, staging copies and backups no longer depend on how long a web request may take.
- Backups work for all five databases on every server, include the app's `/data` files, and download as a normal zip. A restore replaces the data in one step, and a damaged file changes nothing.
- Custom domains and uploaded certificates go live in seconds, without a build. A customer cannot claim a host name of the platform.
- No request is lost while a new version takes over.
- Worker and scheduler commands (Celery and the like) run next to the app. Odoo loads the project's own module folders.
- A failed first deploy says so and keeps the reason. A registry outage no longer stops deploys.

### New

- Go back to an earlier version without a build, deploy any commit, search and filter the deployment history.
- A staging or development environment cannot reach mail servers until you allow it. Every app is told when it is a copy (`RUNCIFY_SAFE_MODE`).
- Backup storages: any number of extra copies on another server (SFTP), S3, Google Drive or a folder. A restore uses whichever copy still exists.
- Stacks from the operator's own source code, stacks for staff only or for some regions, and Contabo servers.
- Plans without a trial start when they are paid. Days, reminders and trial limits are settings.
- Clone with a backup's data or on another version. Imports from another Odoo version are refused with the reason.
- Alerts on disk use and slow answers, certificate dates with a warning, load of whole servers with an e-mail to staff.
- Staff console: platform logs, contact messages, drain, clean and region of a server, DNS test and sync, size of one environment.
- The website can have its own address (`SITE_DOMAIN`). Visitor statistics load only after consent. `./update.sh` updates with a backup first.
- Staff who sign in as a customer cannot change that customer's password, two-factor or keys.
- Fixed: two backups made in the same second could overwrite each other.
- Change a project's region, and copy data from one environment into another. A move keeps the old copy until the new one works.
- Upload large dumps in pieces, a second copy of every backup, Slack, Discord and JSON alerts, an invitation page, Restart, branch suggestions.
- Profile pictures, help articles written in the admin, title and description per public page, cloud servers switched on and off from the staff console, ticket assignment with internal notes, staff project delete in three steps.
- Everyone with the Billing role gets the payment reminders.

### Earlier

- DNS records: the platform creates and removes address records at Cloudflare or Hostinger for projects on their own server (docs/dev/25-dns-and-team-access.md).
- Backup access requests: staff can hide a project's backups; customers ask for access from the Backups tab; grants for all backups or one.
- Staff-written invoices with line items, PDF, reminders, mark paid and receipts.
- GitHub collaborator sync: invite a team member to the repository with their GitHub username, removed with them. New Remove button on the Team tab.
- Hetzner Cloud server provisioning next to Linode.
- AWS EC2 provisioning (boto3) and whole-server snapshots for Linode, Hetzner and AWS, with an optional weekly automatic snapshot.
- Invoice and receipt emails now carry the PDF.
- `manage.py rebrand --name "Acme Cloud" ...` renames the product and the name inside the home page texts (docs/dev/26-rebrand-and-fork.md).
- New-device sign-in emails, and a background-job heartbeat in the admin and in `manage.py doctor`.
- Odoo Enterprise edition: operator source (own repo, the customer's, or both), per-project edition, addons added at build time (docs/dev/27-odoo-enterprise.md).
- New "paper and ink" look for the home page, dashboard and app shell, clearly different from the old indigo theme.
- Interactive UI: quick-jump palette (Ctrl+K), animated numbers, pointer light on cards, staggered entrances, scroll progress; admin search box and every admin page searchable (core/admin_defaults.py).
- Custom roles built on a built-in role (with an optional no-production switch), ticket rating after closing, notification inbox page, e-mail log, Odoo/runtime version change, public address rename, GitHub connection status, and a block on restoring a database from the other Odoo edition.
- Staff sign-in code page redesigned; in dev with no e-mail set up it shows the code, and `manage.py staff_code <email>` prints one for the person running the server.
- Admin login is a split-screen with the same ink and vermilion look. Collapsible sidebar (Ctrl+B). Home page now shows Odoo Community and Enterprise.
- Staff console in the web app (Admin): overview, users, projects, billing, servers and audit log, with a system health panel. Admin home gets "Find a setting", more numbers and the same health panel; read-only pages for uptime checks, metrics, traffic stats and known devices.
- Staff console depth: open a user or manage a project in a side panel (environments with start, redeploy and stop, trial extension, team, backups, activity, sign in as owner), approve or reject bank transfers, and send notifications. The chosen environment's details show right under the environment bar.
- Contextual help in every project tab (domains, backups, logs, monitor, shell, variables, deployments, team, settings) and ten new Help topics with search.
- Fixed: billing tables on phones had their buttons cut off; the page address and meta tags now follow the domain and brand.
- Home page: the price calculator now uses your plans and unit prices (it had fixed numbers); the comparison table is editable under Comparison rows and can be switched off by deleting the rows.

- Browser shell works on a deployed server: `termd` service and `wss://` route in docker-compose.prod.yml, `TERM_GATEWAY_PUBLIC_URL` (docs/install/09-browser-shell.md), and a waiting message on first open. Before this the Shell tab pointed at the visitor's own localhost.
- Security review fixes:
  - Two-factor codes lock for 15 minutes after 5 wrong tries (per account, not per address) and cannot be replayed.
  - Receipts and attachments are stored under random names and served with their real type, a sandboxing policy and no sniffing, so a customer-chosen file name can never run in the admin.
  - Uptime checks refuse domains that resolve to private or internal addresses and no longer follow redirects.
  - The Docker engine refuses branch or commit names that start with a dash and malformed repository names, and limits processes per app container.
  - A bank transfer cannot be approved once the project has a card subscription.
  - Wake-on-visit understands wildcard `DJANGO_ALLOWED_HOSTS` entries.
  - Authorization tests now cover every endpoint added in this round.
- In-app Help page (/help), also in the sitemap.
- Accessibility: form labels are linked to their fields everywhere; 40px touch targets on phones; compact environment list on phones.
- Fresh installs back up to a local folder by default (S3 needed credentials and broke backups); customers see plain wording when storage is down while the operator gets the detail by email.
- Bank-transfer: bank details shown first with a copy button; invoices and manual payments can no longer be deleted from the admin.
- Home page no longer claims a 99.99% uptime guarantee or a deploy-time figure by default.
- Setup checklist on the admin home, `send_test_email` command, `robots.txt`, `sitemap.xml` and `llms.txt`.
- Email notifications for important events (failed backups and deploys, alerts, payments) with a per-person on/off list in Settings.
- Fixes found in a browser pass: tabs no longer clip, project page works on phones, Clone uses a proper dialog, payments and ticket lists are no longer rate-limited like form posts, admin login no longer ends on a 404, customer-facing messages no longer point at operator docs.
- Home page feature cards are editable in the admin (Feature cards).
- Wake on visit: opening a sleeping site starts it and shows a waiting page (`WAKE_ON_VISIT`, docs/dev/24-wake-on-visit.md).
- Request rate, response time, 5xx rate and slow routes from Traefik's access log (docs/dev/23-access-log.md).
- Built-in Docker deployment engine (`DEPLOYMENT_ENGINE=docker`): health-gated blue/green deploys, Traefik routing, databases, logs, stats.
- `setup_runcify` first-run command (plans, pricing, region, this machine, admin login).
- Two-factor sign-in with an authenticator app and recovery codes.
- Support tickets (customer page, staff replies in the admin).
- PDF invoices and receipts.
- Production now refuses to start on the public development secret keys or the fake engine.
- Webhook secret encrypted at rest; default environment domain comes from Branding.
- Frontend routes are code-split.
- Backups are AES-256-GCM encrypted at rest (platform database backup too); old plain backups still restore.
- Project clone (same repo, stack, settings and plan; no data or secrets copied).
- Staging and development environments sleep after idle hours (setting in Admin), Wake and Sleep buttons; Docker cleanup nightly.
- Uptime probes every 5 minutes with history, and customer alert rules (down, CPU, memory) to the notification bell.
- Bank-transfer payments: receipt upload checked by content, staff approval in Admin, renewal reminders and past-due handling.
- Deleting a project now needs the owner, the exact project name and an emailed code (before, any member could delete it in one request). Members can leave a project; owners cannot.
- Docker engine records CPU and memory history every minute for the Monitor charts.
- Admin home shows what needs action: pending transfers, open tickets, firing alerts, failed deploys, suspended projects.
- Live build log: every deploy stage and the Docker build output stream to the Deployments tab (secrets masked).
- Support tickets accept attachments (images, PDF, text; content-checked, privately stored).
- Editable home page: headline, subtitle and FAQ come from Admin, with the built-in text as fallback.
- Sign in with GitHub (verified primary email only, single-use state). Google and GitHub sign-in now also ask for the authenticator code when the account has two-factor (before, Google skipped it).
- Linode server provisioning from the admin (off by default, deletes the machine if setup fails, refuses to destroy a server in use). Mock-tested only.
- Docker engine uses the server's SSH key for remote servers.
- `manage.py doctor`, `manage.py engine_selftest` and `tools/loadtest.py`.
- LICENSE (MIT), CONTRIBUTING, SECURITY, issue and PR templates.
