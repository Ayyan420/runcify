# Staging Refresh from Production

`POST /environments/{id}/refresh-from-production/` -- only valid on a
`staging` environment. This is the concrete implementation of the
workflow `docs/dev/06-odoo-pipeline.md` describes under "refresh staging
from production": rebuild staging from a fresh production snapshot, then
neutralize anything that would otherwise let staging affect the real
world.

## The sequence (`EnvironmentRefreshFromProductionView` / `_seed_environment_from_production`)

1. **Snapshot production first.** Creates a real `BackupRecord(kind=
   pre_migration)` on the *production* environment via `engine.dump_data()`
   -- never refresh staging from a production state you haven't captured.
2. **Restore into staging.** The production dump is restored into staging
   via `engine.restore_data()` -- for the Postgres-backed stacks this is a
   real `pg_dump`/`psql` round trip (run through a `postgres:16-alpine`
   helper container on the database's own Docker network, see
   `deployment_engine/database_backups.py`, since the host's own client
   version doesn't match Coolify-managed Postgres). This is real data
   movement, not a redeploy of the same image.
3. **Neutralize.** `engine.neutralize(staging)` runs immediately after
   the restore. What this does is stack-dependent -- see below.
4. **Audit.** Records `environment.refreshed_from_production` with the
   source backup id and exactly what was neutralized (never a fixed list
   -- computed from what actually ran).

## Neutralization: what's real per stack

Odoo is the only stack with a real, generic, database-level
neutralization mechanism, because Odoo ships one itself:
`deployment_engine/coolify_engine.py`'s `neutralize()` execs Odoo's own
built-in `odoo neutralize` CLI command against the container (confirmed
against a real Odoo 17.0 container). That command:

- sets `ir_config_parameter`'s `database.is_neutralized` key, which
  Odoo's own payment acquirer, outgoing mail server, and IAP modules all
  check before doing anything real (this is the exact mechanism
  Odoo.sh's own staging/dev builds use -- "gets neutralized" on Odoo.sh
  is this command, not a Runcify-specific feature)
- deactivates non-essential `ir.cron` scheduled actions

For every other stack (Django, Flask, Node, plain Dockerfile, ...),
`engine.neutralize()` returns `None` and nothing is disabled at the
database level. This is not a shortcut we're deferring -- it's a real
platform limitation, and one every comparable PaaS shares: Runcify (like
Heroku review apps, Render preview environments, or Railway
environments) has no generic way to know what an arbitrary customer
app's own schema considers "a live payment key" or "a real outbound mail
setting". Only the app's own code can know that, because only it defined
those tables.

**The mitigation for non-Odoo stacks**: every environment gets a
`RUNCIFY_ENVIRONMENT_KIND` env var (`production` / `staging` /
`development`, injected by `_builtin_env()` in `coolify_engine.py`). An
app that wants real self-neutralization on staging checks this variable
itself -- e.g. a Django/Flask/Node app can branch on it to force its own
mail backend to a sink, stub its own payment client, or skip its own
cron/scheduled-job registration when it isn't `"production"`. Runcify
surfaces this in the refresh response as an explicit
`neutralization_note` rather than silently implying every stack got the
Odoo-style treatment.

Nothing here is disabled generically for other stacks (no attempt to
guess and rewrite arbitrary env vars that look like payment/mail keys) --
that would be both unreliable (heuristics on key names) and dangerous
(silently breaking an app that legitimately needs that config in
staging, e.g. a payment provider's own sandbox/test key that should stay
active). If we later want a real generic mechanism, the honest way to
build it is a documented convention (e.g. Runcify refuses to promote a
project unless it opts into checking `RUNCIFY_ENVIRONMENT_KIND`), not a
best-effort scrub.

## Neutralization vs. anonymization

Same distinction `dev/06-odoo-pipeline.md` already draws: neutralizing
disables things that would fire externally (a staging environment must
never actually charge a card or send a real customer an email). It does
**not** mask customer names, emails, or other PII in the copied data --
that's anonymization, a separate feature that does not exist yet on any
stack, Odoo included. `odoo neutralize` does not anonymize Odoo's own
`res.partner` records; it only flips the "is neutralized" flag and
disables cron/outbound integrations. The frontend's staging refresh
button states this plainly rather than letting anyone assume staging
data is scrubbed of real customer PII -- a staging environment refreshed
from production still contains real customer data, just with (for Odoo)
outbound side effects disabled.

If real data anonymization is wanted later (masking emails/names/phone
numbers in the copied dump before it lands in staging), that's a new,
separate feature -- most realistically a configurable
column-allowlist/scrub step run against the dump between `dump_data()`
and `restore_data()`, stack-specific because the schema to scrub is
stack-specific. Nothing today implements this for any stack.

## What's real here (as of this doc)

The full pipeline is real end-to-end and has been run against live
infrastructure: snapshot (`pg_dump` via the Postgres-16 helper
container) -> restore (`psql` via the same) -> neutralize (real `odoo
neutralize` exec for Odoo, real no-op returning `None` for everything
else) -> audit event, verified for Odoo, Django, and Flask staging
environments against a real Coolify-deployed container and confirmed
live via HTTP after each refresh.
