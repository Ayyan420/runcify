# The built-in Docker engine

`DEPLOYMENT_ENGINE=docker` makes Runcify deploy straight through Docker. No
Coolify, Kubernetes or agent to install: the Celery worker talks to the Docker
daemon of the machine it runs on, or to a remote server over SSH.

## What a deploy does

1. Clones the exact commit. The GitHub installation token is handed to git
   through its process environment, never on a command line or on disk.
   `core.autocrlf` is forced off so a Dockerfile is never turned into CRLF.
2. Builds an image: your own Dockerfile (Dockerfile and Odoo stacks), or one
   generated for Node (lockfile, build and start auto-detected, static sites
   served by nginx) and Python (requirements.txt or pyproject.toml).
3. Starts the database container once per environment (Postgres, MySQL,
   MariaDB, MongoDB or Valkey) on a private network, and injects its URL.
4. Runs your migration command in a throwaway container. If it fails nothing
   is switched.
5. Starts the new container on the private network only and probes its health
   path. Only a container that answers joins the proxy network and takes
   traffic. For a few seconds both serve; a request that reaches the closing one is retried on the new one, so none is lost.
   Before it joins, a rule in its own network space stops it from opening connections to other apps there.
6. A failed build, migration or health check removes the new container and
   leaves the running version serving. The error carries the container's output.

Containers run with the plan's CPU and RAM limits, `no-new-privileges`, capped
logs, and a non-root user. Shells use `65534:65534` except Odoo's own user.

## Routing

Domains become Traefik labels (`Host(...)`, TLS through the configured
certificate resolver). Traefik must share a Docker network with the worker's
customer containers: set `DOCKER_PROXY_NETWORK` to Traefik's network
(`traefik-public` in `docker-compose.prod.yml`, `runcify-proxy` otherwise).

## Settings

| Variable | Default | Meaning |
|---|---|---|
| `DOCKER_PROXY_NETWORK` | `runcify-proxy` | network shared with Traefik |
| `DOCKER_SUBNET_POOL` | `10.231.0.0/16` | Docker's own ranges are enough for about 30 networks, and each environment has one. After that they come from here. Change it when your own network uses these addresses |
| `TRAEFIK_CERT_RESOLVER` | `letsencrypt` | resolver name in your Traefik config |
| `TRAEFIK_ENTRYPOINT` | `websecure` | HTTPS entrypoint |
| `IMAGES_KEPT` | `2` | built images kept per environment |
| `DEPLOY_HEALTH_TIMEOUT_SECONDS` | `180` | how long a new version may take to answer |
| `DEPLOY_BUILD_TIMEOUT_SECONDS` | `1800` | build time limit |
| `DEPLOY_SWITCH_SECONDS` | `4` | how long both versions serve while the proxy notices the new one |
| `TRAEFIK_CUSTOM_CERT_RESOLVER` | same as above | resolver for customers' own domains (needs an HTTP or TLS challenge) |
| `TRAEFIK_DYNAMIC_VOLUME` | `runcify-traefik-dynamic` | volume uploaded certificates are written to |
| `BACKUP_FILES_MAX_MB` | `2048` | largest `/data` folder a backup takes |
| `ENGINE_VIA_WORKER` | `False` | `True` only for the web process: it asks the workers instead of using Docker |
| `DEPLOY_PROBE_IMAGE` | `curlimages/curl` | image used to probe the new container |

Remote servers: set the Server's command runner to "SSH + Docker CLI" with
`ssh_user` and `ssh_port`; the engine then adds `-H ssh://user@host`.

## Security note

The worker needs the Docker socket, which is root-equivalent on that host. It is
mounted only into the worker, never the web API, and the worker only builds
what the platform's own pipeline asks for. Run it on a host dedicated to
customer workloads.

## Monitoring, sleep and cleanup

* Every deploy writes its stages and the `docker build` output to a live log (`/api/environments/<id>/build-log/`, shown on the Deployments tab). It lives in the cache for a day and masks passwords, tokens and keys.
* CPU and memory are sampled every minute (`environments.monitoring.collect_metric_samples`) and charted on the Monitor tab for up to 14 days.
* Staging and development environments with no traffic for `staging_sleep_hours` (Admin, platform settings) are stopped; Wake or a deploy starts them.
* Each night dangling images and build cache older than a week are pruned on every active server. Volumes are never touched.

## Where work runs

* Short calls (logs, metrics, stop, start, delete): `deployment_engine/remote.py` sends them to the `ops` queue and waits for the answer.
* Long work (copy production, restore, import, backup, restart, move): `environments/long_ops.py`. The page gets the real answer if it is quick, otherwise "started", and the project is notified if it fails later.

## Data

* Dumps and restores run with `docker exec` inside the environment's own database container (`deployment_engine/db_tools.py`), so they work on any server and the tool always matches the database.
* A Postgres restore loads into a second database and swaps it in only when it loaded cleanly. A damaged file changes nothing.
* A backup holds the database and everything the app keeps in `/data`. Files written anywhere else in a container are lost at the next deploy.
* A copy of production for staging has Odoo's mail servers and scheduled jobs switched off before the app sees it. If it cannot be neutralised it is stopped.
* A move to another server keeps the old copy until the new one works.

## Verified

`deployment_engine/test_docker_live.py` runs all of this against a real Docker and a real Traefik, in CI on every push:

    RUNCIFY_LIVE_DOCKER=1 python manage.py test deployment_engine.test_docker_live

Set `RUNCIFY_LIVE_SSH=user@host:port:/path/to/key` to deploy to another machine instead. `test_docker_engine.py` covers the decision logic without Docker.
