# Deployment Engine Adapter

## Why this exists

Coolify (or Dokploy) does the actual Docker/build/routing work. Runcify's own
code should never call Coolify's API directly from a view or a random
Celery task — every call goes through one adapter module, so:

- Business logic (quotas, permissions, billing) never leans on
  engine-specific behavior.
- Swapping engines later (or adding a second engine for a different region)
  means rewriting one file, not the whole codebase.
- You can unit-test everything above the adapter against a fake engine.

## The interface

```python
class DeploymentEngine(Protocol):
    def deploy(self, environment: Environment, commit_sha: str) -> DeploymentHandle: ...
    def stop(self, environment: Environment) -> None: ...
    def inspect(self, environment: Environment) -> EnvironmentStatus: ...
    def stream_logs(self, environment: Environment, since: datetime | None) -> Iterator[LogLine]: ...
    def set_secrets(self, environment: Environment, secrets: dict[str, str]) -> None: ...
    def delete(self, environment: Environment) -> None: ...
```

Keep this interface narrow. Every method should map to something Coolify's
API already does — resist adding methods that require Coolify to do
something it wasn't designed for; that's a sign the operation belongs in
your own orchestration code instead (e.g. the Odoo staging-refresh sequence
in `dev/06-odoo-pipeline.md` is built out of several adapter calls plus
your own DB copy logic, not a single adapter method).

## The deployment lock rule

Two deployments must never run concurrently against the same Environment.
Before calling `engine.deploy(...)`, the Celery task must acquire a
per-Environment lock (a Postgres row lock or a Redis/Valkey lock with a
TTL) and hold it until the deployment reaches a terminal state
(`succeeded`/`failed`). A second push that arrives mid-deploy gets queued,
not dropped and not run in parallel.

```
webhook received
  -> verify GitHub signature
  -> resolve project + branch -> environment
  -> check subscription status is active/trialing (reject if suspended/expired)
  -> try acquire lock on environment_id
       held -> enqueue and return (will run after current deploy finishes)
       acquired -> create Deployment(status=queued) -> proceed
  -> engine.deploy(environment, commit_sha)
  -> poll/stream status -> update Deployment row as it progresses
  -> on success: create Domain row if first deploy, else no-op
  -> on failure: leave previous container running untouched, mark Deployment failed
  -> release lock
```

The critical guarantee: **a failed deployment must never replace a healthy
running environment.** Coolify's deploy operation should be atomic in this
sense (new container built and health-checked before traffic switches) —
verify this behavior specifically during your Phase 0 technical proof
before relying on it.

## Idempotency

Webhook deliveries can be retried by GitHub. Use the GitHub delivery ID as
an idempotency key — if a Deployment already exists for that delivery ID,
don't create a second one.

## What the adapter does NOT own

- Deciding *whether* a deploy is allowed (quota, subscription status) — that's
  the Celery task's job, before it ever calls the adapter.
- Odoo-specific sequencing (backup before migrate, neutralize staging) —
  that's orchestrated by your own code calling the adapter multiple times,
  documented in `dev/06-odoo-pipeline.md`.
- Billing — the adapter has no idea what a Plan or Subscription is.
