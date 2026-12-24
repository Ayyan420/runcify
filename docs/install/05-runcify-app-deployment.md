# Deploying Runcify Itself

This deploys the platform's own services — not customer apps. These run as
a plain Docker Compose stack on the app server, routed through the same
Traefik instance set up in `install/03-traefik-dns-ssl.md`.

## Install

On a server with Docker, in a clone of this repository:

```bash
./install.sh console.example.com you@example.com
```

| You want | Do |
|---|---|
| Customer apps under your own domain | `APPS_DOMAIN=apps.example.com ./install.sh ...`, and a `*.apps.example.com` DNS record pointing at the server |
| The website on its own address | `SITE_DOMAIN=example.com ./install.sh console.example.com ...`. `www.example.com` is sent to it. Point both names at the server |
| No domain for apps | Nothing. They get `my-shop.203-0-113-7.sslip.io` style addresses |
| Your own Traefik | `COMPOSE_PROFILES= ./install.sh ...`, with Traefik on the `traefik-public` network. See "Your own Traefik" below |
| Other ports | `HTTP_PORT=8080 HTTPS_PORT=8443 ./install.sh ...` (certificates need the real 80 and 443) |

It writes two files, both only once:

- `.env`: the domain, the database password, ports. Read by `docker-compose.prod.yml`.
- `backend/.env`: the app's own settings and keys. **Keep a copy.** Without `FIELD_ENCRYPTION_KEY`, stored secrets and backups cannot be read again.

After changing `backend/.env` (for example to add your GitHub App): `docker compose -f docker-compose.prod.yml up -d`.

## What runs

| Container | Does | Has Docker access |
|---|---|---|
| `traefik` | HTTPS for the console and every app | read only |
| `frontend`, `backend` | the web app and its API | **no** |
| `celery-worker` | builds, backups, restores, scheduled jobs | yes |
| `celery-ops` | short questions of the console: logs, metrics, stop, start | yes |
| `celery-beat` | the clock for scheduled jobs. Never run two | no |
| `termd` | the browser terminal | yes |
| `migrate` | updates the database, then stops | no |
| `postgres`, `valkey` | the platform's own data and queue | no |

Whoever controls Docker controls the server, so the part that faces the internet does not get it: `ENGINE_VIA_WORKER=True` makes the API hand those calls to the workers. Set it only for `backend`.

## Your own Traefik

It needs the Docker provider, the `traefik-public` network and:

- `--serversTransport.forwardingTimeouts.dialTimeout=1s`, or visitors can wait for a container that is just closing during a deploy;
- a file provider on the volume `runcify-traefik-dynamic` (mounted at `/dynamic`), or certificates customers upload are not used;
- a certificate resolver named `letsencrypt` that can answer for names in your customers' DNS zones: the HTTP or TLS challenge. If yours uses a DNS challenge for a wildcard, add a second one and set `TRAEFIK_CUSTOM_CERT_RESOLVER` to its name in `backend/.env`.

## Update

```bash
./update.sh             # now
./update.sh --nightly   # by itself every night, --manual stops it
```

It backs up the platform's own database, fetches the newest version and runs `./install.sh`. If the new version does not start, it puts the one before it back. It does nothing when you changed files here by hand. Nightly updates are handy for a trial; on a server with customers, read the [changelog](../../CHANGELOG.md) and update by hand.

The database is brought up to date before the new version starts. Customer apps keep running: they are not part of this stack.

Next: `install/06-monitoring-stack-setup.md`.

## Where data lives

`docker-compose.prod.yml` keeps these on named Docker volumes, so they survive redeploys:

| Volume | Holds |
|---|---|
| `runcify_postgres_data` | the database |
| `runcify_private` | payment receipts and support attachments |
| `runcify_backups` | customer backups, when the backup target is "Local directory" (the default) |
| `runcify_media`, `runcify_static` | uploaded logos and collected static files |

Back up the volumes with your normal server backups. A local backup folder is on the same machine as the apps, so it does not protect against losing the server: in the admin, under Branding & platform, point backups at S3-compatible storage or Google Drive. The admin home shows a reminder until you do.
