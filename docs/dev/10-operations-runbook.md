# Operations Runbook (MVP: single server)

## Daily/weekly routine

- Check Grafana host dashboard: disk headroom, memory pressure, any
  crash-looping containers.
- Confirm the nightly billing reconciliation job (`dev/07-billing-state-
  machine.md`) actually ran and its log shows no unexpected errors.
- Confirm the last scheduled backup for each production Environment
  succeeded (`BackupRecord` created, non-zero size).

## Testing a restore (do this on a real schedule, not "eventually")

A backup that has never been restored is an assumption, not a guarantee.
Monthly, pick one production Environment at random:
1. Restore its latest BackupRecord into a throwaway Environment.
2. Confirm the app boots and health-checks pass.
3. Confirm data looks sane (spot-check a few records).
4. Record the result — set `BackupRecord.verified_restored_at`.
5. Tear down the throwaway environment.

## Incident: a customer's production environment is down

1. Check `Environment.status` and the latest `Deployment` — was this caused
   by a deploy, or did a running container crash on its own?
2. If caused by a deploy: the previous container should still be
   untouched per the deploy-sequence guarantee in `dev/05-deployment-
   engine-adapter.md` — if traffic didn't already fail over, manually
   route back to the last known-good image while you investigate.
3. If a crash-loop with no recent deploy: check container logs (Loki),
   check host resource pressure (Grafana) — OOM-killed is the most common
   cause on undersized plans.
4. Write down what happened and the fix — this becomes an AuditEvent plus,
   for anything customer-visible, a note you can hand to the customer.

## Incident: host disk filling up

- Identify what's growing: customer data volumes, Docker image/layer
  buildup, or log retention. `docker system df` first.
- Prune unused images/build cache regularly (automate this — a cron
  `docker system prune` with sane filters, not a manual habit).
- If it's genuinely customer data growth: this is a capacity-planning
  signal, not just a cleanup task — track it toward "when do I need a
  second server."

## Onboarding a second server (first step past single-server MVP)

1. Provision the new server, run the same Ansible playbook used for server
   #1 (`install/02-server-provisioning-ansible.md`) — this must be
   push-button repeatable, never manual SSH-and-configure.
2. Register it with Coolify as an additional deployment target.
3. Point new *projects* at it (placement decision made at project-creation
   time in Runcify's backend); existing projects on server #1 stay there.
4. Moving an already-running project to the new server is a distinct,
   deliberate migration (copy data, cut over DNS/routing, verify, decommission
   old) — never something that happens implicitly just because capacity
   exists elsewhere.

## Rotating/renewing things

- Let's Encrypt certs auto-renew via Traefik — confirm this is actually
  firing (check cert expiry dates in Traefik's dashboard periodically; a
  silent renewal failure is invisible until it's an outage).
- Rotate the GitHub App's webhook secret and your Stripe API keys on a
  reasonable cadence, and immediately if you suspect exposure.

## What "you" are, operationally, at MVP scale

At single-server, single-operator scale, you are the on-call. There's no
separate SRE team to hand this runbook to yet — it exists so future-you (or
a first hire) doesn't have to reconstruct these procedures from memory
during an actual incident.
