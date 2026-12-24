# Backups and restore

## What is saved

The database and the files in `/data` (for Odoo, the filestore) of production, together, on the schedule of your plan. Backups are encrypted. You can also press **Create backup** at any time.

A safety backup is made before an Odoo update, a restore, an import, and before data is copied over an environment.

How long backups are kept depends on your plan. Backups you make by hand and safety backups have their own number of days, set by the provider. Your code is not in a backup: it is in your GitHub repository.

## Restore

| Into | Who | What happens |
|---|---|---|
| Staging or development | Owner, Manager, Admin | The data there is replaced. Use this to check a backup |
| Production | Owner only | A code is e-mailed to the owner and a confirmation has to be typed. The data of production is replaced, after a safety backup |

A damaged backup changes nothing: it is loaded beside the old data and takes its place only when it is complete.

## Download and import

**Download** gives a zip with `dump.sql` and your files. An Odoo backup has the layout Odoo itself uses.

**Import** loads your own database file. The file is checked first: an Odoo database of another version or edition is refused, because Odoo could not start on it.

If the tab says backups are hidden, ask for access there. The provider answers by e-mail.

Next: [Billing and trial](08-billing-and-trial.md).
