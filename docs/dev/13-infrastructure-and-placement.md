# Infrastructure Registry, Pricing, and Placement

This is the layer between "a customer bought a plan" and "which physical
server is actually running their containers" — the piece your own
research (Linode/AWS comparison) was describing. It lives entirely in the
Ops Panel; customers never see a `Server` row directly.

## The `Server` model

Every server you've provisioned — a Linode instance, an EC2 box, whatever
— gets a row: provider, region, total CPU/RAM/disk, whether it's shared
(pooled across customers) or dedicated (pinned to one workspace), and what
it costs you (`monthly_cost_cents`, for your own margin visibility, never
exposed to customers).

Registering a server here does **not** provision it — you still create the
actual Linode/EC2 instance and run the Ansible playbook
(`install/02-server-provisioning-ansible.md`) and register it with your
deployment engine (`install/04-deployment-engine-setup.md`) yourself. This
row is Runcify's record of "this server exists and has this much room,"
used only for the scheduling decision below.

## Pricing: computed from components, not hand-typed

`PricingRule` defines what one unit of a resource costs: price per vCPU,
per GB RAM, per GB storage, per worker process, optionally scoped to a
specific stack (an Odoo worker costs something; a Node app has no
`worker` dimension at all, so its Plans just have `production_workers=0`
and that component contributes nothing).

A `Plan`'s price is computed by `Plan.recalculate_price()`, which sums
`(production + staging resources) × the matching PricingRule` and writes
the result into `Plan.price_monthly_cents`/`price_annual_cents`. A
stack-specific rule (`stack="odoo"`) overrides the any-stack rule
(`stack=""`) for that resource type.

**This is a deliberate two-step process, not a live formula**: change a
`PricingRule`, then run "Recalculate price from current pricing rules" (a
Django Admin action) on the Plans you want updated. A `Subscription`
already created against a Plan keeps whatever price was on that Plan at
signup — updating the Plan's price later does not retroactively reprice
existing customers. If you want to reprice an existing subscription,
that's a deliberate, separate operator action (not built yet — flag it as
a gap if you need bulk repricing before this matters).

## Placement: shared pool vs. dedicated

`deployment_engine/placement.py`'s `select_server_for_environment()` runs
once, at project creation, and decides which `Server` a new `Environment`
lands on:

- **`Plan.requires_dedicated_server = True`** (Enterprise tier): find the
  `Server` where `is_dedicated=True` and `dedicated_to_workspace` matches
  this customer's workspace. If none exists, project creation fails with a
  clear 400 — **Runcify does not automatically provision a new VM.** An
  operator has to stand up the dedicated server and register it here
  first. This is intentional: automating real-money cloud provisioning is
  a much bigger, riskier piece of work than this MVP scope covers.
- **Otherwise** (shared pool): scan all `Server` rows with
  `is_dedicated=False, status="active"`, and pick whichever has the most
  free RAM that still fits the plan's requirement
  (`Server.free_ram_mb()`, which sums the RAM already committed to that
  server's non-stopped Environments). Simple best-fit bin-packing — no
  CPU-overcommit modeling yet, matching the "don't overcommit RAM, CPU can
  be overcommitted a bit" guidance from the original infra research.

If no shared server has room, creation fails with a 400 telling the
operator to add capacity — this is your signal to provision another
server, not a bug to route around.

Both the dedicated-required and no-capacity failures happen inside the
same `transaction.atomic()` block as the rest of project creation
(`projects/serializers.py`), so a placement failure never leaves an
orphan `Project` row with nowhere to run — verified by testing the
rejection path and confirming no partial rows survive.

## What customers see vs. what operators see

`GET /projects/{id}/environments/` returns only `region` (e.g.
`"eu-frankfurt"`) — never the server's name, provider, hostname, or cost.
Which specific `Server` an Environment landed on, and what it costs you,
is Ops-Panel-only information (`environments/admin.py` shows the `server`
FK). This follows the same boundary as the rest of `dev/08-security-
model.md`: customers get operationally useful information, not your
internal infrastructure map.

## What this does not do yet

- No automated cloud provisioning (spinning up a new Linode/EC2 instance
  via their API when capacity runs low) — a human registers new `Server`
  rows after manually provisioning the machine.
- No CPU-overcommit-aware placement — only RAM is checked against actual
  usage; CPU headroom is assumed fine at MVP scale.
- No live migration of an existing Environment to a different server —
  `dev/10-operations-runbook.md`'s "moving a project to a new server" is
  still a manual, deliberate operation, not something placement triggers
  automatically.
