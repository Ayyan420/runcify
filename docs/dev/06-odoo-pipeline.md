# Odoo Deployment Pipeline (MVP: single pinned version)

MVP ships **one** Odoo version (pick 17, the current LTS-ish community line
at time of writing — confirm against Odoo's current release before you
commit). Multiple versions and version-upgrade tooling are Phase 2, not MVP.

## The image

Build one base image, `runcify-registry/odoo-17-base`, containing:
- Odoo Community source pinned to a specific commit/tag (not `latest`)
- Matching Python version and system dependencies
- A `wkhtmltopdf` build compatible with that Odoo version
- Your own entrypoint script (handles `-u`/`-i` module flags, health check
  endpoint, graceful shutdown)

The customer's Git repository contains **only their custom addons** and a
`runcify.yaml` (or similar) declaring which addons to load — never the Odoo
core source. This mirrors Odoo.sh's own model and keeps customer repos small
and free of upstream noise.

## Deploy sequence (production)

```
1. Webhook -> resolve to production Environment (must be default branch)
2. Acquire environment lock (see dev/05-deployment-engine-adapter.md)
3. Clone commit into isolated build workspace
4. Validate: manifest files parse, declared dependencies are installable
5. Build image: base image + customer addons layered in, tag with commit sha
6. Run image in a disposable throwaway container against a scratch DB,
   confirm addons install cleanly (`-i` on a fresh DB) -- catches broken
   addons before they ever touch the customer's real database
7. Take a BackupRecord (kind=pre_migration) of the current production DB + filestore
8. Put Odoo in maintenance mode (serve a maintenance page via Traefik)
9. Start new container against the real production DB, run `-u <changed_modules>`
   (never blind `-u all` -- diff which addons changed since the last successful
   deploy and update only those)
10. Health check: Odoo responds 200 on its health endpoint, worker processes up
11. Route traffic to new container, exit maintenance mode
12. Record Deployment(status=succeeded, image_ref=..., git_commit_sha=...)

   On failure at any step from 5-11: do NOT tear down the previous container.
   Mark Deployment failed, leave production exactly as it was before this
   deploy started, alert.
```

Steps 7-11 are why the Odoo pipeline is its own module and not just a call
to `engine.deploy()` — it's several adapter calls (start disposable
container, set secrets, swap routing) orchestrated by your own Celery task,
with a backup and a maintenance window in between.

## Staging

Staging deploys skip the maintenance-window dance (staging downtime doesn't
matter) but still go through build + disposable-DB validation before
touching staging's real DB.

## "Refresh staging from production" (MVP: manual button, not automatic)

1. Take a fresh BackupRecord of production (DB + filestore)
2. Restore that dump into staging's DB and filestore, replacing whatever
   was there
3. **Neutralize**, before staging starts up:
   - Disable outgoing mail server config (point it at a dev/null relay)
   - Disable or pause scheduled actions (cron jobs) that talk to the outside
     world — payment capture, external API syncs, webhooks
   - Rotate any API keys/secrets that were copied in from production to a
     staging-scoped placeholder
4. Start staging, run health check

Explicitly **not** included in "neutralize": masking customer names/emails
inside the data. That's anonymization, a separate feature, not implied by
neutralization — say this plainly in the UI so nobody assumes staging data
is PII-scrubbed when it isn't.

## Database strategy

One PostgreSQL container per Environment (not shared/pooled across
projects), with its own credentials and its own persistent volume. Costs
more than a shared cluster but makes backup, restore, and "delete this
environment" trivially correct — there's no risk of one customer's restore
touching another's data because there's no shared instance to get it wrong on.

## What's explicitly deferred past MVP

- Multiple Odoo versions (17/18/19 selectable)
- Version upgrade workflow (17→18) as a distinct migration product
- Data anonymization (vs. just neutralization) for staging
- Automatic (vs. manual-button) staging refresh on a schedule
