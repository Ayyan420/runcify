# Backup Schedules

`Plan.scheduled_backups_per_day` controls how *often* a scheduled backup
runs. `Plan.backup_retention_daily` controls how many of them are *kept*.
`Plan.backup_retention_weekly` is a plan field but has no rotation tier to
apply against yet -- see "What this does not do yet" below.

## How it works

`environments.tasks.run_scheduled_backups` runs hourly via celery-beat
(`runcify/celery.py`'s `beat_schedule`). For every `running` production
Environment with an active/trialing subscription:

1. Look up its plan's `scheduled_backups_per_day`. `0` means manual-only —
   no new backup is taken for that plan this cycle (retention/pruning
   below still runs regardless).
2. Compute the interval: `24 hours / scheduled_backups_per_day` (e.g. 3/day
   → every 8 hours).
3. Find the most recent `BackupRecord(kind="scheduled")` for this
   environment. If less than one interval has elapsed since it, skip
   taking a new one -- not due yet.
4. Otherwise, create a new `BackupRecord(kind="scheduled")` via a real
   `engine.dump_data()` call, written to whichever backup target
   `PlatformConfig.backup_target` selects (local directory or
   S3-compatible storage -- `environments/backup_storage.py`).
5. `_prune_scheduled_backups()` then enforces `backup_retention_daily`:
   keep the most recent N `kind="scheduled"` `BackupRecord`s for this
   environment, delete the storage object and DB row for the rest. Runs
   every cycle, independent of whether step 4 took a new backup this run
   -- lowering a plan's retention count takes effect on existing backups
   the next hour, not only on future ones.

Hourly is coarse on purpose: even a plan's highest realistic
`scheduled_backups_per_day` (a handful) stays accurate to within an hour,
without the job running every few minutes for no real benefit.

## What never gets auto-deleted

Only `kind="scheduled"` backups are subject to retention pruning.
`kind="manual"` (a customer explicitly clicked "back up now") and
`kind="pre_migration"` (an automatic safety-net snapshot taken right
before a staging refresh, promote, or restore-to-production) are never
pruned by this task -- they were requested for a reason, not routine
rotation, so they stay until someone deletes them deliberately.

## Why staging isn't included

Only `kind="production"` environments are scheduled. This matches
`docs/dev/06-odoo-pipeline.md`'s existing backup strategy note ("Staging:
usually no backup; recreate from Git and production/staging data") --
staging environments can always be refreshed from a production backup
instead of needing their own schedule.

## Configuring it

Set `Plan.scheduled_backups_per_day` and `Plan.backup_retention_daily` in
the Ops Panel (Django Admin -> Billing -> Plans -> "Storage and backups")
per plan -- e.g. Starter plans might get `1`/day kept for `7` days,
Business `3`/day kept for `14`. This is a plan-wide setting for MVP, not a
per-customer override; a customer on a given plan gets that plan's
schedule and retention, full stop.

## What this does not do yet

`backup_retention_weekly` has no real rotation tier to apply against: the
schema only tracks one scheduled-backup kind, so there's no way today to
distinguish "this scheduled backup is this environment's weekly one" from
"this is just another daily one." A genuine daily/weekly grandfather-
father-son rotation (keep 7 dailies, plus 4 additional weeklies going back
further) would need a schema change -- tagging which rotation tier a
scheduled backup belongs to at creation time -- not just a second
retention count read alongside the first. Until that's built,
`backup_retention_weekly` is stored and shown in the plan payload but has
no effect.

Everything else in this pipeline is real and tested: the scheduling
decision (is a backup due), the actual data capture (a real `pg_dump`/
`psql`-equivalent via `deployment_engine`, not a stub), and the retention
enforcement above (`environments/tests.py`'s `ScheduledBackupPruningTests`).
