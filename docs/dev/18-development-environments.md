# Development Environments

Unlike production and staging (created automatically, exactly one each, at
project-creation time), development environments are created **on demand**,
one per branch a customer opts into, and start **empty** — no data is
copied in from production. This is the key difference from staging: a
staging refresh (`dev/20-staging-refresh.md`) exists specifically to give
staging a copy of real data; a development environment never gets one
automatically.

## API

- `POST /projects/{id}/environments/development/` — body `{"branch": "..."}`.
  Rejects with 409 if a development environment for that branch already
  exists, or if there's no active subscription, or if placement has no
  capacity (same `NoCapacityAvailable` path as project creation, see
  `dev/13-infrastructure-and-placement.md`).
- `DELETE /environments/{id}/` — development environments only.
  Production and staging are permanent for a project's lifetime and this
  endpoint rejects deleting them with a 400 — tearing those down only
  happens through the billing lifecycle (`dev/07-billing-state-machine.md`).

## Data model

`Environment.kind` gained a third value, `"development"`. The uniqueness
constraint changed from `(project, kind)` to `(project, kind, branch)` —
production and staging still only ever have one row each in practice (the
view layer only ever creates one of each), but development can have many,
distinguished by branch.

## Sizing and placement

A development environment is placed and sized the same way as staging
(`select_server_for_environment(..., "staging")`) — there's no separate
"development" resource tier in `Plan`. If that turns out to be too
generous (or too stingy) once real usage data exists, add a dedicated
tier then; don't guess at one now.

## What's still a gap

A plan can switch development environments off (`dev_instances_allowed`), but
there is no quota on how many a project can have. `dev/16-backup-schedules.md`'s
scheduled backups explicitly skip non-production environments, so this
doesn't inflate backup costs, but it does inflate compute placement load.
Worth a per-plan cap once this is a real cost problem, not before.
