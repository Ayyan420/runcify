# Backups and Restore

## Automatic backups

Your production environment is backed up automatically. Backups are stored
securely off your application server, so they're safe even if something
happens to the server itself.

## Manual backups

You can trigger a backup at any time from your environment's **Backups**
tab — useful right before making a risky change.

## Restoring

Restoring never overwrites your running environment directly. Instead,
choosing **Restore** from a backup creates it in a new, separate
environment so you can verify everything looks right before deciding what
to do with it (for example, promoting it to replace production, or just
inspecting the data).

## What's included in a backup

For Odoo projects, backups capture both your database and your uploaded
files (the filestore) together, so a restore brings back a complete,
consistent copy — not just one or the other.

## What a backup does not do

A backup is a snapshot of your data — it does not protect your source
code, which lives safely in your GitHub repository regardless of anything
that happens to your Runcify environment.

## About staging data

Staging environments are not backed up the same way production is. If you
need staging to reflect real data, you can refresh it from a recent
production backup — this feature is being expanded; for now, contact
support if you need this done for your project.

Next: [Billing and Trial](08-billing-and-trial.md).
