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
| | Point staging/dev at another branch | have |
| | List branches without building them | missing |
| | Keep a staging awake | have |
| | Start / stop / restart a container | partial (sleep, wake, redeploy) |
| | Which image and commit is running, pin the base image (revision card) | have |
| | Deploy a chosen commit | partial |
| | Rebuild without cache | have |
| Domains | Free address, custom domains, upload own certificate | have |
| | Step-by-step DNS guide | have |
| | Real DNS check with a Verify button | have |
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


## Added since this table was first written

| Feature | Status |
|---|---|
| Seven project roles: Owner, Manager, Admin, Developer, Tester, Billing, Viewer, one shared permission table (`projects/roles.py`) shown on the Team tab | have |
| Only the Owner makes a Manager; Manager cannot touch production data, repository settings, Enterprise source or deletion | have |
| Staging access: the Owner limits who may change staging and development | have |
| GitHub collaborators list, search, invite and remove, separate from the team | have |
| Features tab: what is on for this project, with the reason when something is off | have |
| Owner is told when someone else opens a production terminal | have |
| Revision card: running image and commit, pin the base image | have |
| Backup retention rules for manual and safety backups, switch to stop deleting | have |
| Sign in and sign up with e-mail and password, e-mail code, Google and GitHub | have |
| Staging word and free-address card with DNS record cards on the Domains tab | have |

## Backup and billing rules compared

| Rule | Reference platform | Here |
|---|---|---|
| Scheduled backup retention | days set by the platform, customer may choose | plan count (daily and weekly) |
| Manual and safety backup retention | days set by the platform | days set in Platform settings (30 and 7 by default) |
| Delete expired backups can be switched off | yes | yes |
| Copies of a backup in several storages, weekly check | yes | missing |
| Trial reminders, trial end stops the app, payment within a grace brings it back, then purge | yes, days editable | yes (past due, grace, suspended, purge), days are constants |
| Warn days editable in the admin | yes | missing |
| Backup health alert when the last backups failed | yes | partial (failed backup notifies the owner) |

## Still missing (honest list)

Added in the latest pass (with tests, not yet run on a real server): large dumps upload in 2 MB pieces with a progress bar and retry (`backups/upload/`), a second copy of every backup in another storage with a weekly check and automatic fallback on restore (`PlatformConfig.backup_copy_target`), Slack, Discord and generic JSON webhook alerts per project (stored encrypted, https and public addresses only), first and last name in the account, and ticket assignment with internal staff notes, a staff three-step project delete (exact name, a code e-mailed to the staff member, a written reason; the owner is told), a Restart button per environment (and the Coolify engine can now start a stopped app again). The invitation e-mail now opens a real invitation page (it used to land on the login page and never joined anyone). Sign-in with Google or GitHub matches by e-mail, so there is no stored link to unlink.

Still open: profile picture, OAuth link and unlink in account, documentation articles CMS, per-page SEO, cloud server power on and off, capacity check before paying, change region, plan check before a change, billing contact role, copy any environment's data into another.

The reference platform's staff sections were compared from its code. Only its project tabs (Overview to Settings) were walked again in a browser in the latest pass.
