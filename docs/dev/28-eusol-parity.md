# Compared with the reference platform (eusol)

The reference platform is the author's earlier, closed project. Its code was read against this one, four times (last on 24 December 2026). This page says what is the same, what works differently and what is still not proven. Correct it when something changes.

## The same in both

| Area | What |
|---|---|
| Projects | Create from GitHub (own account or an organization), templates, clone (empty or with a backup's data, on another version), move to another region, delete with an e-mailed code, rename |
| Environments | Production, staging and development, copy data between them, merge a branch, keep awake, sleep and wake, start, stop, restart |
| Deploys | On push, by hand, a chosen commit, back to an earlier version without a build, automatic rollback, pinned base image, searchable history, live build log |
| Safety | A copy of Odoo has e-mail, payments and scheduled jobs off; staging and development of any stack cannot reach mail servers until you allow it; imports from the wrong Odoo edition or version are refused |
| Domains | Free address, own domains, own certificates, DNS guide and check, a warning before a certificate expires |
| Backups | Scheduled, manual, safety copies, several storages at once including SFTP, weekly check, large uploads, restore from any copy that still exists, access requests |
| Monitoring | Metrics, logs, traffic, uptime, alerts on CPU, memory, disk, slow answers and downtime, load of the whole server with a warning to staff |
| Teams | Roles, custom roles, invitations, GitHub collaborators, limits on who may change staging |
| Money | Trials (days, grace and reminders are settings), plans without a trial that start when paid, a limit on trials per customer, card, bank transfer (and changing between the two), own invoices that can be paid by card, add-ons, plan checks |
| Staff | Users (turn off, or delete when nothing of value goes with the account), projects, sign in as a customer (without access to their passwords, keys or production restores), size of one environment, servers (drain, clean, region, power), DNS test and sync, contact messages, platform logs, audit log, notifications |
| Set-up | Stacks from the operator's own source code, Odoo Enterprise, stacks for staff only or for some regions, cloud servers at Linode, Hetzner, AWS and Contabo, website on its own address, visitor statistics after consent, site ownership files for Google and Bing |

## Different on purpose

| Reference platform | Here |
|---|---|
| An agent program runs on every server | SSH and Docker, nothing to install on a server ([Docker engine](21-docker-engine.md)) |
| Staff pages for every setting | Daily work in the web app, settings in the admin panel |
| Accounts are linked to GitHub or Google by hand | Matched by e-mail address, so there is nothing to link |

## Only here

Django, FastAPI, Flask, Node.js and any Dockerfile next to Odoo; MySQL, MariaDB, MongoDB and Valkey next to PostgreSQL; a one-command install; an MIT licence; deploys against a real Docker in CI.

## Where the reference platform is ahead

- A plan with its own server buys that server at the cloud provider by itself after the payment, with a size per plan and provider. Here staff add the server first (Console, Servers); without one, the project cannot be created.
- It has run on the internet with a real domain, certificates, e-mail and GitHub. This one has not yet run for paying customers.
- These parts are tested here only against stand-ins, because they need a real account: GitHub App and organizations, Stripe, e-mail delivery, Let's Encrypt, Google Drive, DNS providers, Linode, Hetzner, AWS, Contabo, and the Odoo Enterprise build.

Neither platform moves apps to another region by itself when a region fails.
