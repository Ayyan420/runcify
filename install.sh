#!/usr/bin/env bash
# Installs Runcify on this server: secrets, containers, database, first plans, admin login.
#
#   ./install.sh                                    asks two questions
#   ./install.sh console.example.com you@example.com   asks nothing
#
# Safe to run again: it keeps the secrets it made and only updates the containers.
# Optional: APPS_DOMAIN=apps.example.com for the free addresses of customer apps (needs a *.apps.example.com DNS record).
#           SITE_DOMAIN=example.com to give the public website its own address, apart from the console (www.example.com is sent there too).
#           Without APPS_DOMAIN, apps get an address made from this server's IP (sslip.io), which needs no DNS at all.
set -euo pipefail
cd "$(dirname "$0")"

say() { printf '\n\033[1m%s\033[0m\n' "$*"; }
die() { printf '\nStopped: %s\n' "$*" >&2; exit 1; }
random() { head -c "$1" /dev/urandom | base64 | tr -d '\n=' | tr '+/' '-_'; }

command -v docker >/dev/null || die "Docker is not installed. Install it first: https://docs.docker.com/engine/install/"
docker info >/dev/null 2>&1 || die "This user cannot use Docker. Run this with sudo, or add the user to the docker group and sign in again."
docker compose version >/dev/null 2>&1 || die "The Docker Compose plugin is missing (docker compose version)."

DOMAIN="${1:-${DOMAIN:-}}"
EMAIL="${2:-${ADMIN_EMAIL:-}}"
[ -n "$DOMAIN" ] || [ ! -f .env ] || DOMAIN=$(sed -n 's/^DOMAIN=//p' .env)
[ -n "$EMAIL" ] || [ ! -f .env ] || EMAIL=$(sed -n 's/^ACME_EMAIL=//p' .env)
[ -n "$DOMAIN" ] || read -rp "Address of the console, for example console.example.com: " DOMAIN
[ -n "$EMAIL" ] || read -rp "Your e-mail (admin login, and certificate notices): " EMAIL
[[ "$DOMAIN" =~ ^[A-Za-z0-9.-]+\.[A-Za-z0-9-]+$ ]] || die "'$DOMAIN' is not a host name."
[[ "$EMAIL" == *@*.* ]] || die "'$EMAIL' is not an e-mail address."

SITE_DOMAIN="${SITE_DOMAIN:-}"
[ -z "$SITE_DOMAIN" ] || [[ "$SITE_DOMAIN" =~ ^[A-Za-z0-9.-]+\.[A-Za-z0-9-]+$ ]] || die "'$SITE_DOMAIN' is not a host name."
WWW_DOMAIN="${WWW_DOMAIN-${SITE_DOMAIN:+www.$SITE_DOMAIN}}"

if [ ! -f .env ]; then
  say "Writing .env"
  umask 077
  cat > .env <<ENV
DOMAIN=$DOMAIN
# The public website on its own address, and the www name that is sent on to it. Empty: the website is on DOMAIN too.
SITE_DOMAIN=$SITE_DOMAIN
WWW_DOMAIN=$WWW_DOMAIN
ACME_EMAIL=$EMAIL
POSTGRES_DB=runcify
POSTGRES_USER=runcify
POSTGRES_PASSWORD=$(random 24)
# Remove "proxy" if you already run your own Traefik on the traefik-public network.
COMPOSE_PROFILES=${COMPOSE_PROFILES-proxy}
HTTP_PORT=${HTTP_PORT:-80}
HTTPS_PORT=${HTTPS_PORT:-443}
ENV
fi
DB_PASSWORD=$(sed -n 's/^POSTGRES_PASSWORD=//p' .env)

if [ ! -f backend/.env ]; then
  say "Writing backend/.env with fresh keys"
  umask 077
  cat > backend/.env <<ENV
# Keep a copy of this file somewhere safe. Without FIELD_ENCRYPTION_KEY, stored secrets and backups cannot be read again.
DJANGO_SECRET_KEY=$(random 48)
FIELD_ENCRYPTION_KEY=$(head -c 32 /dev/urandom | base64 | tr '+/' '-_')
DEBUG=False
DJANGO_ALLOWED_HOSTS=$DOMAIN${SITE_DOMAIN:+,$SITE_DOMAIN}
FRONTEND_URL=https://$DOMAIN
SITE_URL=${SITE_DOMAIN:+https://$SITE_DOMAIN}
CORS_ALLOWED_ORIGINS=https://$DOMAIN${SITE_DOMAIN:+,https://$SITE_DOMAIN}
CORS_ALLOWED_ORIGIN_REGEXES=
POSTGRES_DB=runcify
POSTGRES_USER=runcify
POSTGRES_PASSWORD=$DB_PASSWORD
POSTGRES_HOST=postgres
POSTGRES_PORT=5432
VALKEY_URL=redis://valkey:6379/0
DEPLOYMENT_ENGINE=docker
DEFAULT_ENVIRONMENT_DOMAIN=${APPS_DOMAIN:-}
# Fill these in to connect GitHub and take card payments: docs/install/07-secrets-and-integrations.md
GITHUB_APP_ID=
GITHUB_APP_SLUG=
GITHUB_APP_PRIVATE_KEY=
GITHUB_APP_WEBHOOK_SECRET=
GITHUB_APP_CLIENT_ID=
GITHUB_APP_CLIENT_SECRET=
STRIPE_SECRET_KEY=
STRIPE_WEBHOOK_SECRET=
ENV
elif ! grep -q "^POSTGRES_PASSWORD=$DB_PASSWORD\$" backend/.env; then
  die "backend/.env already exists and has another database password than .env. Move one of the two away and run this again."
fi

docker network inspect traefik-public >/dev/null 2>&1 || docker network create traefik-public >/dev/null
compose() { docker compose -f docker-compose.prod.yml "$@"; }

say "Building (a few minutes the first time)"
# A slow or shaky connection: what was downloaded is kept, so trying again goes on from there.
for attempt in 1 2 3 4; do
  compose build --quiet && break
  [ "$attempt" -lt 4 ] || die "The images could not be built. Check the messages above and this server's internet connection, then run this again."
  say "Trying the build again ($attempt)"
done
say "Starting"
compose up -d --remove-orphans

say "First plans, region and admin user"
SERVER_IP="${SERVER_IP:-$(curl -4 -fsS -m 8 https://api.ipify.org 2>/dev/null || true)}"
# In the worker: it is the one that sees this machine's Docker.
compose exec -T celery-worker python manage.py setup_runcify --admin-email "$EMAIL" ${SERVER_IP:+--server-ip "$SERVER_IP"}
compose exec -T celery-worker python manage.py doctor || true

say "Done: https://$DOMAIN   (admin panel: https://$DOMAIN/admin/)"
[ -z "$SERVER_IP" ] || echo "DNS: point $DOMAIN${SITE_DOMAIN:+, $SITE_DOMAIN, www.$SITE_DOMAIN}${APPS_DOMAIN:+ and *.$APPS_DOMAIN} at $SERVER_IP. The certificate comes by itself a moment after that."
cat <<TXT

The admin panel asks for a code by e-mail. Until e-mail is set up, get the code here:
  docker compose -f docker-compose.prod.yml exec backend python manage.py staff_code $EMAIL

Next: connect GitHub and e-mail, docs/install/07-secrets-and-integrations.md
Keep a copy of backend/.env somewhere else: without its keys, backups cannot be read.
TXT
