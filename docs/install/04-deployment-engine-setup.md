# Deployment Engine Setup

The built-in engine needs no setup: `./install.sh` sets `DEPLOYMENT_ENGINE=docker`, and Runcify deploys through this server's Docker. Go on
with `install/05-runcify-app-deployment.md`. To add more servers, see "Remote servers" in `dev/21-docker-engine.md`.

The rest of this page is only for the older alternative, where Coolify does the deploying (`DEPLOYMENT_ENGINE=coolify`).

## With Coolify

## Install

Follow Coolify's official self-hosted install script on the app server —
it installs itself as a Docker Compose stack. Run it after
`install/02-server-provisioning-ansible.md` (Docker must already be
present) and before you deploy Runcify itself, since Runcify's backend will need
Coolify's API reachable.

## Bind Coolify to a private/internal address only

Coolify's own web UI must **not** be public — it's an ops tool, not
customer-facing. Either:
- Bind it to `localhost`/an internal Docker network and access it only via
  SSH tunnel, or
- Put it behind Traefik with an auth middleware restricted to your IP.

Never let this be reachable from the open internet without authentication
in front of it — it has the keys to every customer container.

## Register the app server as a deployment target

Even in single-server MVP, Coolify's model expects you to register the
server it should deploy to (this is also what makes adding server #2 later
just "register another server," per `dev/10-operations-runbook.md`).

1. In Coolify, add a "Server" pointing at the same machine (or a dedicated
   SSH key Coolify uses to manage Docker on it).
2. Confirm Coolify can reach the Docker daemon and create a test container
   successfully.

## Generate an API token for Runcify's backend

Coolify's API token is what the deployment engine adapter
(`dev/05-deployment-engine-adapter.md`) authenticates with. Generate one
scoped as narrowly as Coolify allows, store it in
`install/07-secrets-and-integrations.md`'s secrets file — never commit it,
never log it.

## Configure internal command execution

Odoo module updates and Odoo filestore backup/restore need a command inside
the running app container. Prefer the free/open-source path:

1. Create a restricted SSH key on the backend worker host.
2. Allow that key to SSH into the app server as a user that can run
   `docker ps` and `docker exec` for deployed containers.
3. In Django Admin, edit the matching `Server` row:
   - `command_runner`: `SSH + Docker CLI`
   - `ssh_user`: the SSH username
   - `ssh_port`: usually `22`
   - `ssh_key_path`: absolute path to the private key on the backend worker

Runcify finds containers by the Docker labels it sets during deployment
(`runcify.environment_id`, `runcify.project_id`), then runs internal
maintenance commands with `docker exec`. This avoids depending on Coolify's
version-specific command-execution endpoint.

If your self-hosted Coolify version has a verified app command-exec API, you
can instead choose `Coolify API` on the `Server` row and set
`COOLIFY_EXEC_ENABLED=True`.

## Run the technical proof here, not later

Before writing a single line of Runcify backend code, manually verify through
Coolify directly:
1. Deploy one Odoo container from a test repo → confirm it starts, is
   reachable, survives a redeploy without losing its database.
2. Deploy one Node.js app from a test repo → confirm build + deploy works
   via Railpack/Nixpacks-style detection.
3. Trigger a deploy failure on purpose (bad Dockerfile) → confirm the
   previously running container is untouched (the atomicity guarantee
   `dev/05-deployment-engine-adapter.md` depends on).
4. Pull logs for a running container via Coolify's API → confirm this data
   is available in a form your adapter can consume.

If any of these don't hold, you need to know now — before your billing,
quota, and multi-tenant logic are built on top of assumptions about how the
engine behaves. This is the "Phase 0 technical proof" from the roadmap,
concretely.

Next: `install/05-runcify-app-deployment.md`.
