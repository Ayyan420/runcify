# Backup Schedules

`Plan.scheduled_backups_per_day` controls how *often* a scheduled backup
runs. `Plan.backup_retention_daily`/`backup_retention_weekly` control how
many are *kept*, as a real grandfather-father-son rotation (see below).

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
   S3-compatible storage -- `environments/backup_storage.py`). Flagged
   `is_weekly_marker=True` if it's the first scheduled backup taken for
   this environment in the current ISO calendar week (`_is_new_iso_week`
   compares ISO (year, week) against the environment's last marked
   backup) -- that flag is what `backup_retention_weekly` keys off below.
5. `_prune_scheduled_backups()` then enforces retention as a real
   grandfather-father-son rotation, unioning two independent "keep" sets:
   - `backup_retention_daily`: the N most recent `kind="scheduled"`
     backups, full stop.
   - `backup_retention_weekly`: the M most recent `is_weekly_marker=True`
     backups -- these survive even after they've aged out of the daily
     window, so a customer can recover "yesterday" *and* "4 weeks ago",
     not just the last N backups regardless of how far apart they land.

   Everything outside both sets gets its storage object and DB row
   deleted. Runs every cycle, independent of whether step 4 took a new
   backup this run -- lowering a plan's retention counts takes effect on
   existing backups the next hour, not only on future ones.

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

## What's real here

Everything in this pipeline is real and tested: the scheduling decision
(is a backup due), the actual data capture (a real `pg_dump`/
`psql`-equivalent via `deployment_engine`, not a stub), the weekly-marker
tagging, and the daily/weekly retention enforcement above
(`environments/tests.py`'s `ScheduledBackupPruningTests` -- including a
test that a weekly-marked backup survives after aging out of the daily
window, which is the actual point of having a weekly tier at all).

One real limitation: `is_weekly_marker` only ever tags one backup per ISO
week (the first one taken that week) -- there's no separate monthly/
yearly tier beyond that, and no way to pick a specific historical backup
as "keep this one forever" outside of `kind="manual"` (which is never
auto-pruned). If you want a longer-horizon tier than weekly, that's a
similar addition to this one (another boolean flag + another retention
count), not yet built.

## Copies in more places

Every active **Backup storage** (admin, Infrastructure) gets a copy of each finished backup: SFTP, S3-compatible, Google Drive or a folder. Copies are encrypted like the original and one is read back every week. A restore or download uses the main copy, and any other copy when the main one is gone. Deleting a backup deletes its copies. The backups of a deleted project are kept for "Deleted backup days", then removed everywhere.
