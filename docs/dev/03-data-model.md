# Data Model (MVP scope)

Every table uses a UUID primary key. Business records use soft deletion
(`deleted_at` nullable timestamp) — never hard-delete a Customer, Project,
Subscription, or Deployment; hard-delete is reserved for genuinely transient
data (e.g. expired dev environments after their data is gone). Deployment
history is immutable — never update a Deployment row's outcome after the
fact, append a new one instead.

## Entities

```
User ─┬─< WorkspaceMembership >─┬─ Workspace ──< Server (dedicated_to, optional)
      │                          │
      │                          └─< Project >─┬─< GitHubInstallation
      │                                          │
      │                                          ├─< Subscription >─ Plan ──< PricingRule (computes Plan price)
      │                                          │
      │                                          └─< Environment >─┬─< Deployment
      │                                                              ├─< Domain
      │                                                              ├─< Secret
      │                                                              ├─< BackupRecord
      │                                                              └── Server (placement, operator-only visibility)
      │
      └─< AuditEvent (actor = User, target = any of the above)
```

See `dev/13-infrastructure-and-placement.md` (Server, PricingRule,
placement) and `dev/14-payment-providers.md` (payment_provider field on
Subscription) for the full design behind the entities below that
reference them.

### User
- `id`, `email` (unique), `password_hash`, `email_verified_at`, `created_at`
- MVP: no roles yet beyond "member of a workspace." Role-based permissions
  (Owner/Admin/Developer/Tester) are Phase 4 — see `docs/README.md` scope note.

### Workspace
- `id`, `name`, `owner_id` (FK User), `created_at`
- A signup creates exactly one User and one Workspace for MVP (no invites yet).

### Project
- `id`, `workspace_id`, `name`, `stack` (enum: `odoo`, `node`, `python_django`,
  `python_fastapi`, `python_flask`, `dockerfile`), `stack_version` (e.g. `"17"`
  for Odoo, `"20"` for Node — nullable for stacks without a version choice),
  `created_at`, `deleted_at`

### GitHubInstallation
- `id`, `project_id` (1:1 for MVP), `installation_id` (GitHub's), `repo_full_name`,
  `default_branch`, `repo_source` (enum: `imported`, `generated` — whether
  the customer picked an existing repo or Runcify created it for them, see
  below), `webhook_secret` (encrypted), `created_at`
- One GitHub App installation is scoped to the repos the customer explicitly
  selected during install — Runcify never sees repos they didn't pick.
- **Creating a new repo** (`repo_source=generated`) is a separate code path
  from importing one: GitHub Apps can't create a repository under a
  personal account using only the installation token — that requires a
  user-to-server OAuth token (the customer authorizes Runcify as
  themselves, not just installs the app). Runcify requests this at connect
  time when the customer chooses "Create a new repository," generates the
  repo from a maintained starter template via GitHub's "generate from
  template" API, then adds it to the existing app installation. The
  OAuth user token is used once, at creation time, and discarded — it is
  not stored or reused for anything else.

### Plan
- `id`, `name`, `stack` (which stacks this plan applies to, or `null` = any),
  `production_cpu`, `production_ram_mb`, `production_workers` (Odoo-specific,
  0 for stacks without worker processes), `staging_cpu`, `staging_ram_mb`,
  `storage_gb`, `included_staging_count`, `backup_retention_daily`,
  `backup_retention_weekly`, `requires_dedicated_server` (bool — Enterprise
  tier), `price_monthly_cents`, `price_annual_cents`, `is_active`
- A Plan is a static catalog row you define in the ops panel, not something
  customers construct field-by-field.
- `price_monthly_cents`/`price_annual_cents` are **computed**, not hand-typed
  — see `PricingRule` below and `dev/13-infrastructure-and-placement.md`.

### PricingRule
- `id`, `resource_type` (enum: `cpu_core`, `ram_gb`, `storage_gb`, `worker`,
  `staging_environment`), `stack` (blank = any stack, or a specific stack
  that overrides the any-stack rule), `unit_price_monthly_cents`,
  `unit_price_annual_cents`, `is_active`
- The source of truth for what a unit of resource costs. `Plan.recalculate_price()`
  sums `plan resources × matching PricingRule` into the Plan's stored price —
  see `dev/13-infrastructure-and-placement.md` for the full mechanics and why
  this is a deliberate two-step process (edit rule → recalculate affected
  Plans), not a live formula recomputed per-request.

### Subscription
- `id`, `project_id` (1:1 for MVP — one plan per project, per the design
  decision that each project has its own billing), `plan_id`, `status`
  (enum: `trialing`, `active`, `past_due`, `grace`, `suspended`, `expired`,
  `cancelled`), `billing_period` (`monthly`/`annual`), `trial_ends_at`,
  `current_period_end`, `payment_provider` (default `"stripe"`),
  `provider_customer_id`, `provider_subscription_id`, `created_at`
- See `dev/07-billing-state-machine.md` for the full status transition table,
  and `dev/14-payment-providers.md` for why `payment_provider` exists (Stripe
  is the first of possibly several processors, chosen per-Subscription).

### Server
- `id`, `name`, `provider` (enum: `linode`, `aws_ec2`, `hetzner`, `other`),
  `region`, `hostname_or_ip`, `total_cpu`, `total_ram_mb`, `total_disk_gb`,
  `is_dedicated`, `dedicated_to_workspace_id` (nullable, only set when
  `is_dedicated`), `tags`, `monthly_cost_cents` (operator-internal, never
  customer-facing), `status` (enum: `active`, `maintenance`,
  `decommissioned`), `deployment_engine_ref`, `created_at`
- Operator-managed infrastructure inventory — customers never see this
  model, only the `region` string of the Environment they're placed on (see
  Environment below). Full design: `dev/13-infrastructure-and-placement.md`.

### Environment
- `id`, `project_id`, `kind` (enum: `production`, `staging`), `branch` (git
  branch name it tracks), `status` (enum: `provisioning`, `running`,
  `stopped`, `failed`, `deleting`), `container_ref` (opaque ID from the
  deployment engine), `db_ref` (for Odoo: which Postgres DB), `server_id`
  (which Server this is scheduled onto — set once at project-creation time
  by `deployment_engine/placement.py`, never chosen by the customer),
  `created_at`
- MVP creates exactly 2 Environments per Project at deploy time: one
  `production` mapped to the default branch, one `staging` mapped to a
  branch the customer names (defaults to `staging` if it exists, otherwise
  the customer is asked to pick one). Development environments (per-branch,
  on-demand) are Phase 4, not MVP.

### Deployment
- `id`, `environment_id`, `git_commit_sha`, `image_ref` (or digest), `status`
  (enum: `queued`, `building`, `testing`, `deploying`, `succeeded`, `failed`,
  `rolled_back`), `triggered_by` (enum: `push`, `manual`), `started_at`,
  `finished_at`, `log_ref` (pointer into Loki, not the raw log text)
- Append-only. A retry creates a new Deployment row, it never mutates a
  failed one in place — see `dev/05-deployment-engine-adapter.md` for why.

### Domain
- `id`, `environment_id`, `hostname`, `kind` (enum: `default_subdomain`,
  `custom` — MVP only issues `default_subdomain`), `ssl_status` (enum:
  `pending`, `active`, `error`), `created_at`

### Secret
- `id`, `environment_id`, `key`, `value_encrypted`, `created_at`
- Encrypted at rest (see `dev/08-security-model.md`). Never logged, never
  returned in plaintext by any API except the one write-time call that sets it.

### BackupRecord
- `id`, `environment_id`, `kind` (enum: `scheduled`, `pre_migration`,
  `manual`), `storage_key` (path in S3-compatible bucket), `size_bytes`,
  `checksum`, `created_at`, `verified_restored_at` (nullable — set the last
  time this specific backup was proven restorable)

### BrandConfig
- `id`, `product_name`, `logo_url`, `favicon_url`, `primary_color`,
  `support_email`, `default_environment_domain` (the `apps.yourdomain.com`
  suffix), `updated_at`
- A single row for MVP (one platform, one brand). "Runcify" is only this
  codebase's engineering codename — the name/logo/colors customers actually
  see are read from this table at runtime, not hardcoded in the frontend.
  See `dev/11-branding-and-white-label.md` for what's DB-dynamic vs.
  build-time-static, and why this is worth doing even before you need
  multi-brand/white-label (Phase 4+).

### AuditEvent
- `id`, `actor_user_id` (nullable, for system-triggered events), `action`
  (e.g. `deployment.triggered`, `environment.shell_opened`,
  `subscription.status_changed`), `target_type`, `target_id`, `metadata`
  (JSON), `created_at`
- Every state-changing action writes one of these. This is what makes the
  Phase-1 launch checklist item "every deployment is traceable to actor" true.

## Multi-tenant query rule

Every query that touches Project, Environment, Deployment, Domain, Secret,
or BackupRecord **must** filter by the requesting user's Workspace →
Project ownership chain, at the ORM/query-set level, not just at the view
layer. Put this in a shared base queryset/manager so it's structurally hard
to forget, not something each view author has to remember.
