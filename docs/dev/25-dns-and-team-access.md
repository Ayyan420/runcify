# DNS records, backup access, staff invoices, GitHub team sync

Four operator features that were gaps next to eusol. All are off or invisible until you use them.

## DNS records (infrastructure/dns.py)

One wildcard record (`*.apps.example.com` -> your main server) covers every project on that server. A project on a
different server (a dedicated one, or a second shared one) needs its own record. With this on, the platform makes and
removes those records for you after each successful deploy, and when an environment is deleted.

Admin, DNS settings: pick Cloudflare or Hostinger, the zone (`example.com`, must contain `DEFAULT_ENVIRONMENT_DOMAIN`),
the API token, tick Enabled, then run the action "Test connection". Cloudflare: a token with Zone > DNS > Edit on that one
domain. Records are DNS only (no proxy), so your own certificate is used.

Safety: only records the platform created (listed read-only under Managed DNS records) are ever changed or deleted; each
write names one exact name; a DNS failure never fails a deploy, it shows on the settings page and emails the operator at
most once an hour. Servers with an address like `127.0.0.1` or a hostname instead of an IP are skipped.

## Backup access requests (environments/backup_access.py)

By default a project's backups are open to its team. Untick "Backups open" on a project to hide them from everyone on the
customer's side, owner included. Backups keep being taken. The Backups tab then explains this and offers a short request form;
you are emailed. In the admin, Backup access requests: write a reply (the person is told by bell and email) or use "Give them
all backups of the project (30 days)". For finer control add a Backup grant: one person, all backups or one backup, with an
optional end date. Listing, creating, downloading, restoring and importing all check this; staff always see everything.

## Staff-written invoices (billing/custom_invoices.py)

Admin, Custom invoices, Add: choose the customer's workspace, a heading, add lines (description, quantity, unit price), save.
The number (`CINV-YYYYMMDD-001`) and total are worked out, and the owner is emailed. It shows under Settings, Billing history,
with a PDF. Reminders go out 3 days before the due date and 1, 7, 14 and 30 days after (nightly job). When the money arrives
(bank transfer, anything) use "Mark paid"; the customer is told and gets a receipt PDF. Unpaid ones can be cancelled. They
cannot be deleted.

## GitHub team sync (projects/github_access.py)

When inviting someone you can add their GitHub username. When they accept, they are invited to the project's repository
(write access for developers and admins, read for testers and billing viewers). Removing them from the team (Team tab, Remove)
takes them off the repository and cancels an unaccepted invitation. GitHub trouble never blocks the team change; the member
shows "GitHub failed". Needs the GitHub App to have the "Administration: read and write" repository permission. GitHub sends the
person an invitation to accept; we cannot see whether they did.
