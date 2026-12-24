# Security Model (MVP scope)

## Threat model in one sentence

Customers upload and run executable code (app source, Odoo addons) on
shared infrastructure — the platform's core job is making sure that code
can never read another customer's data, reach the management network, or
escape its container.

## Tenant isolation

- **Docker network per project**: each Project's containers sit on their
  own Docker network, not a shared bridge network. Containers in Project A
  cannot open a connection to Project B's containers by design, not by
  convention.
- **Database credentials per environment**: every Environment's Postgres
  container/database has its own generated username/password, never a
  shared superuser or shared instance credential reused across projects.
- **No Docker socket exposure**: nothing customer-facing (build containers,
  runtime containers, the future web shell) ever gets the Docker socket
  mounted in. Only the deployment engine (Coolify) and your own backend
  talk to Docker, and both run on infrastructure customers never reach.
- **Resource limits enforced by the runtime, not just displayed in the UI**:
  CPU/RAM limits are Docker `--cpus`/`--memory` flags set by the deployment
  engine adapter from the Plan's values, not just numbers shown on a
  pricing page. A dashboard saying "2 vCPU" means nothing if the container
  can actually consume the whole host.
- **Query-level tenant filtering**: see the multi-tenant query rule in
  `dev/03-data-model.md` — every ORM query for Project/Environment/
  Deployment/Domain/Secret/BackupRecord filters by the requesting user's
  Workspace ownership, enforced in a shared base manager so it can't be
  skipped by a new view forgetting to add a filter.

## Secrets

- Encrypted at rest (`Secret.value_encrypted` — use your framework's field-
  level encryption or an external secrets store; never plaintext in the DB).
- Injected into containers at start time as environment variables by the
  deployment engine, never baked into an image layer, never written to a
  log line (scrub secret values from anything captured into Loki).
- A Secret's plaintext value is returned by the API only on the single
  write call that sets it — every subsequent read returns a masked value.

## GitHub App scope

- Repository-scoped installation, not org-wide — the customer picks exactly
  which repos Runcify can see during the GitHub install flow.
- Request only the permissions actually needed (contents: read for pulling
  code, deployments: write if you use GitHub's deployment status API); do
  not request org-admin or broader scopes "in case you need them later."

## Webhooks and the public API surface

- GitHub and Stripe webhook endpoints verify signatures before processing
  anything (see `dev/07-billing-state-machine.md`), and are idempotent.
- Rate-limit the orchestration/deploy-trigger endpoints — a malicious or
  buggy client hammering `/environments/{id}/deploy/` shouldn't be able to
  exhaust build capacity for other tenants.

## Staff access

- The Ops Panel (Django Admin) requires a separate staff account, not a
  regular customer login with a flag — staff accounts live outside the
  customer Workspace model entirely.
- MFA required for staff accounts before this goes anywhere near real
  customer data.
- Every staff action that touches a customer's Project/Environment writes
  an AuditEvent, same as customer actions — "staff can inspect the audit
  trail" from the launch checklist requires staff actions to *be in* that
  trail too.

## Build isolation

- The build step (compiling a customer's image) runs in a context separate
  from the running production containers — a malicious `Dockerfile` or
  build script shouldn't have a path to production secrets or the
  management network. MVP: builds run via the deployment engine's own
  isolated build step; verify what isolation Coolify actually provides here
  during the Phase 0 technical proof rather than assuming.

## What MVP explicitly does NOT yet defend against

Be honest about this rather than overclaiming:
- Kernel-level tenant escape (containers share a host kernel; this is not
  VM-grade isolation). Acceptable for an invite-only pilot with known
  customers; **not** acceptable before opening unrestricted public trials —
  that requires a reviewed stronger-isolation design (e.g. gVisor, or
  per-tenant VMs) first, per the original plan's phased approach.
- Disk quota enforcement beyond what the plan advertises (needs filesystem/
  storage-level quotas, not just a number in the dashboard) — track this as
  a known gap until implemented, don't claim it's enforced if it isn't.

## Pre-launch security checklist

Same as the plan's launch checklist — worth repeating here since this is
the file someone will check before flipping the "invite real customers"
switch:
- [ ] Two test accounts cannot see each other's projects, logs, domains, backups
- [ ] Docker socket is not reachable from any customer-facing container or API
- [ ] Secrets never appear in captured logs
- [ ] Resource limits verified by actually exceeding them in a test container
- [ ] Staff accounts have MFA enabled

## GitHub access

The App's token can read every repository of an installation, whoever asks, and installation ids can be guessed. So `github_integration/access.py` asks GitHub, with the person's own sign-in, what they may open, and every use of an installation is checked against that answer: listing repositories, detecting a stack, creating a project. The sign-in carries a one-time `state` tied to the account that started it.

## Unconfirmed addresses

An account with an unconfirmed address cannot create projects (`accounts/emailverify.py`), so free trials cannot be collected with made-up addresses. The rule is off while the installation cannot send e-mail, and never applies to staff.

## Sessions

A new password ends every session made with the old one (`CHECK_REVOKE_TOKEN`). When a person proves an address for the first time (Google, GitHub, an e-mailed code or a reset link), a password and SSH keys that were set before that stop working, because whoever registered the address may have been someone else. Two-factor is never dropped that way.

Staff signed in as a customer cannot pay, delete, change the account, download backups or replace production data.
