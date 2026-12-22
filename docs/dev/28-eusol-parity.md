# Feature parity with the reference platform (eusol)

A complete comparison, made by reading the reference platform's code (85 models, about 630 documented behaviours, every console page) and checking each against this codebase. Status: **have**, **partial**, **missing**. Update it when you add something.

## Customer console

| Area | Feature | Status |
|---|---|---|
| Projects | Dashboard cards, table view, activity rail, search | have |
| | Create: stack settings per stack, framework presets, edition (Odoo), live summary, capacity of plan | have |
| | Capacity check before paying ("is there room on a server now?") | missing |
| | Rename, change repository / branch / token | partial (runtime settings only) |
| | Change region (move a project) | missing |
| | Change stack version (not Odoo) | have |
| | Staging address word (prefix) | have |
| | Rename the free address | have |
| | Delete with emailed code and typed name | have |
| | Deleted-project records | partial (soft delete, admin filter) |
| Environments | Production / staging / development, environment bar with details | have |
| | Merge or rebase one branch onto another | have |
| | Refresh staging from production | have |
| | Copy any environment's data into another (not production) | missing |
| | Point staging/dev at another branch | missing |
| | List branches without building them | missing |
| | Keep a staging awake | missing |
| | Start / stop / restart a container | partial (sleep, wake, redeploy) |
| | Which image and commit is running (revision card) | missing |
| | Deploy a chosen commit | partial |
| | Rebuild without cache | have |
| Domains | Free address, custom domains, upload own certificate | have |
| | Step-by-step DNS guide | have |
| | Real DNS check with a Verify button | missing |
| Variables | Per-environment variables, secrets write-only, warnings | have |
| | Paste a whole `.env` | partial |
| Backups | Create, download, restore to staging, production restore with code, import | have |
| | Hidden backups with access requests | have |
| | Upload of very large dumps in pieces with progress | missing |
| | Copies in several storages | missing |
| | Edition-safe restore | have |
| Monitoring | Metrics, uptime, alerts, logs, traffic stats | have |
| Shell | Browser terminal and SSH | have |
| Team | Roles, custom named roles, GitHub collaborator sync | have |
| | "Manager" co-owner role | missing |
| | GitHub collaborators list and user search | missing |
| | Per-environment staging access (who may change staging) | missing |
| | Invitation preview page before sign-in | partial |
| Billing | Billing page (all projects), invoices page with filters and PDFs | have |
| | Change plan, add-ons, bank transfer, card | have |
| | "Can this project be on this plan?" check before confirming | missing |
| | History of every plan and add-on change | partial |
| | Billing contact who can pay without owning | missing |
| Support | Tickets with replies, files, ratings | have |
| | Migration request for an Odoo version change | missing |
| Account | Password, two-factor, SSH keys, notification e-mail choices | have |
| | Profile picture, first and last name | missing |
| | Link and unlink GitHub / Google sign-in | missing |
| | Notification matrix (bell and e-mail per event), Slack / Discord / webhook | partial (e-mail per kind) |

## Staff console (Admin in the web app)

| Section | Eusol | Here |
|---|---|---|
| Overview with system health | yes | have |
| Infrastructure: server charts, regions table, cloud and DNS | yes | have (charts from recorded app usage, not host agents) |
| Users: open, sign in as, turn off, delete preview | yes | have (delete in the admin panel) |
| Projects: manage panel, environments start/stop/redeploy, billing override, team, backups, activity | yes | have (trial extension; plan override in the admin panel) |
| Billing, Invoices with create and CSV | yes | have |
| Backup requests, Payments, Notifications with audiences and log | yes | have |
| Servers | yes | partial (list; add, drain and clean in the admin panel) |
| Audit log, System setup link | yes | have |
| Staff project delete in three steps with a code | yes | missing |
| Staff version override | yes | missing |
| Send a test e-mail | yes | missing |

## Admin panel (Django)

| Feature | Status |
|---|---|
| Setup guide as tiles with DONE / TODO | partial (checklist and health panel) |
| Find a setting in plain words | have |
| System health | have |
| Global search (Ctrl+K), every list searchable and filterable | have |
| Landing page content: hero, cards, FAQ, comparison, footer links, social links, team, contact and team texts | have |
| SEO: site title, description, image; per-page SEO | partial (site only) |
| Documentation articles editor | missing |
| Alert rules, uptime checks, metric records | have (read only) |
| Backup policy and schedules | partial (per plan) |
| Regions with provider and per-plan price | partial (no per-region price) |

## Infrastructure and agents

| Feature | Status |
|---|---|
| Deploy over SSH and Docker | have (the reference uses a node agent: different design) |
| Create servers at Linode, Hetzner, AWS | have |
| Whole-server snapshots | have |
| Drain a server, clean leftovers | missing |
| Power a cloud server off and on | missing |
| Rotate a server's credential | n/a (SSH keys) |
| Move an environment to another server | partial (dedicated-server migration) |

## Not built on purpose
Automatic failover between regions, per-region prices. See the README's "Known limits".
