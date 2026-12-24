# Configuration reference

Two places hold configuration: environment variables (secrets and infrastructure, set before start) and the admin panel (choices that change while the platform runs). Copy `backend/.env.example` to `backend/.env` and edit. Run `python manage.py doctor` to check an install.

## Environment variables

### Core
| Variable | Default | What it does |
|---|---|---|
| `DJANGO_SECRET_KEY` | dev key | Signing key. Set a long random value in production. |
| `DEBUG` | `False` | Never `True` on a public server. |
| `DJANGO_ALLOWED_HOSTS` | `localhost,127.0.0.1` | Comma-separated hostnames the API answers to. |
| `FIELD_ENCRYPTION_KEY` | dev key | Encrypts stored tokens and secrets. Generate your own, back it up; losing it makes stored secrets unreadable. |
| `FRONTEND_URL` | `http://localhost:5173` | Public address of the web app (used in e-mail links). |
| `SITE_URL` | same as `FRONTEND_URL` | Address of the public website when it differs from the console. `install.sh` sets it from `SITE_DOMAIN`. |
| `PLATFORM_LOGS` | on unless `DEBUG` | Keeps the newest log lines of every part for Admin, Platform logs. |
| `CORS_ALLOWED_ORIGINS` | local | Origins allowed to call the API. |
| `DEFAULT_ENVIRONMENT_DOMAIN` | `apps.example.com` | Base domain for project addresses (`name.apps.example.com`). Needs a wildcard DNS record. |

### Database and queue
| Variable | Default |
|---|---|
| `POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_HOST`, `POSTGRES_PORT` | `runcify` / `localhost` / `5432` |
| `VALKEY_URL` | `redis://localhost:6379/0` (Celery broker and cache) |

### Deploying
| Variable | Default | What it does |
|---|---|---|
| `DEPLOYMENT_ENGINE` | `fake` | `docker` (built-in, recommended), `fake` (simulated, UI work only), `coolify` (legacy). |
| `BEHIND_CLOUDFLARE` | `False` | `True` only when all traffic comes through Cloudflare (orange cloud). Then sign-in records show the visitor's address and not Cloudflare's. |
| `DOCKER_PROXY_NETWORK` | `runcify-proxy` | Docker network Traefik shares with apps. |
| `DOCKER_SUBNET_POOL` | `10.231.0.0/16` | Addresses for the networks of environments once Docker has used up its own ranges (about 30). Change it when your own network uses these. |
| `TRAEFIK_CERT_RESOLVER` | `letsencrypt` | Traefik resolver for HTTPS. |
| `IMAGES_KEPT` | `2` | Old images kept per environment for rollback. |
| `WAKE_ON_VISIT` | `False` | Wake a sleeping staging when someone opens its address. |
| `TRAEFIK_ACCESS_LOG` | empty | Path of Traefik's JSON access log, for traffic stats. |

### Shell
| Variable | Default |
|---|---|
| `TERM_GATEWAY_HOST`, `TERM_GATEWAY_PORT`, `TERM_GATEWAY_PUBLIC_URL` | `127.0.0.1`, `2223`, empty (browser terminal) |
| `SSH_GATEWAY_HOST`, `SSH_GATEWAY_PORT` | `127.0.0.1`, `2222` (SSH shell) |

### GitHub, sign-in and payments
| Variable | What it does |
|---|---|
| `GITHUB_APP_ID`, `GITHUB_APP_SLUG`, `GITHUB_APP_PRIVATE_KEY`, `GITHUB_APP_WEBHOOK_SECRET`, `GITHUB_APP_CLIENT_ID`, `GITHUB_APP_CLIENT_SECRET` | Your GitHub App. Give it Contents (read), Metadata, Webhooks, and Administration (read and write) if you want team members added to repositories. |
| `GOOGLE_OAUTH_CLIENT_ID`, `GOOGLE_OAUTH_CLIENT_SECRET` | "Sign in with Google". |
| `STRIPE_SECRET_KEY`, `STRIPE_WEBHOOK_SECRET` | Card payments. Optional: bank transfer works without them. |

### Backups and servers
| Variable | Default | What it does |
|---|---|---|
| `BACKUP_ENCRYPTION_KEY` | empty | Encrypts backups at rest. Back it up with the platform. |
| `BACKUP_LOCAL_DIR` | `backend/backups` | Local backup folder (use S3-compatible storage in production). |
| `ALLOW_CLOUD_PROVISIONING` | `False` | Lets operators create cloud servers from the admin. |
| `PROVISION_SSH_KEY_PATH` | empty | Private key the platform uses for new servers. Empty: one is made and kept in `SERVER_KEYS_DIR`. |
| `SERVER_KEYS_DIR` | `server_keys` | Where that key is kept. Back it up. |
| `AUTO_SERVER_SNAPSHOTS` | `False` | Weekly whole-server snapshots of cloud servers. |
| `AUTO_SNAPSHOT_KEEP` | `3` | How many automatic snapshots to keep per server. |

Cloud provider tokens are read from the variable named in **Cloud provider accounts**, for example `env:HETZNER_TOKEN`. AWS uses `ACCESS_KEY_ID:SECRET_ACCESS_KEY`. Contabo uses `CLIENT_ID:CLIENT_SECRET:API_USER:API_PASSWORD`.

## Settings in the admin panel
- **Platform configuration**: currency, trial days, staging sleep hours, disk reserve, backup storage, payment providers, platform backups, minimum staging and production sizes.
- **Brand configuration**: everything visible to customers (see [Customizing the look](05-customizing-theme-and-ui.md)).
- **Email configuration**: how e-mail is sent.
- **Stack configuration / Database options**: what customers can deploy.
- **Plans / Pricing rules**: what it costs ([Plans, pricing and sizing](04-plans-pricing-and-sizing.md)).
