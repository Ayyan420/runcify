#!/bin/bash
# docs/dev/06-odoo-pipeline.md's entrypoint: "handles -u/-i module flags,
# health check endpoint, graceful shutdown." Layered on top of the
# official odoo image rather than building Odoo from source -- that image
# already carries a correct, maintained Odoo + Python + wkhtmltopdf combo
# for its tag, which is exactly what docs/dev/06 asks the base image to
# contain; reinventing that from source would just be a slower, worse copy
# of upstream's own build.
#
# Runcify injects Postgres connection details as HOST/PORT/USER/PASSWORD
# (see deployment_engine/coolify_engine.py's _builtin_env, which sets
# these specifically for stack=="odoo" to avoid its generic PORT variable
# colliding with Odoo's own meaning of PORT here: the Postgres port, not
# the HTTP port). DB_NAME, ODOO_ADDONS_PATHS and ODOO_MODULES are
# Runcify-specific additions this entrypoint reads directly.
set -euo pipefail

DB_NAME="${DB_NAME:?DB_NAME is required}"
EXTRA_ADDONS_PATH=""
# The folders from the project's settings, and the repository's own root. Only folders that really hold a module count: Odoo refuses to
# start when an addons path has none.
IFS=',' read -ra PATHS <<< "${ODOO_ADDONS_PATHS:-},."
for p in "${PATHS[@]}"; do
  dir="/mnt/extra-addons/${p# }"
  if [ -n "$p" ] && compgen -G "$dir/*/__manifest__.py" > /dev/null; then
    EXTRA_ADDONS_PATH="${EXTRA_ADDONS_PATH:+$EXTRA_ADDONS_PATH,}$dir"
  fi
done
echo "runcify-entrypoint: your module folders: ${EXTRA_ADDONS_PATH:-none found}"
ADDONS_PATH="${ODOO_ENTERPRISE_PATH:+$ODOO_ENTERPRISE_PATH,}/usr/lib/python3/dist-packages/odoo/addons${EXTRA_ADDONS_PATH:+,$EXTRA_ADDONS_PATH}"

COMMON_ARGS=(--db_host="$HOST" --db_port="$PORT" --db_user="$USER" --db_password="$PASSWORD" --database="$DB_NAME" --addons-path="$ADDONS_PATH")

# Does this database already have Odoo's own tables? A brand-new
# Coolify-provisioned Postgres database never does -- this is exactly the
# gap that broke the first real Odoo deploy tested against this image:
# Odoo doesn't self-initialize `base` on an empty database, it needs an
# explicit `-i` pass once. Runcify's own docs/dev/06 pipeline is meant to
# do that as a disposable-container validation step *before* this
# container ever starts against the real database; this check is the
# entrypoint's own safety net for the (very real, already hit once)
# case where that hasn't happened yet -- e.g. this environment's first
# deploy ever.
TABLE_EXISTS=$(PGPASSWORD="$PASSWORD" psql -h "$HOST" -p "$PORT" -U "$USER" -d "$DB_NAME" -tAc \
  "SELECT EXISTS (SELECT FROM information_schema.tables WHERE table_name = 'ir_module_module');" 2>/dev/null || echo "f")

if [ "$TABLE_EXISTS" != "t" ]; then
  echo "runcify-entrypoint: '$DB_NAME' has no Odoo tables yet -- running first-time init (-i base)."
  # runcify.yaml's "install" list (base always included) -- the customer
  # repo's own initial-install module set, distinct from odoo_modules
  # (targeted updates on a database that already has real data).
  INIT_MODULES="base"
  if [ -f /mnt/extra-addons/runcify.yaml ]; then
    YAML_INSTALL=$(python3 -c "
import sys, yaml
try:
    with open('/mnt/extra-addons/runcify.yaml') as f:
        doc = yaml.safe_load(f) or {}
    modules = doc.get('install', [])
    print(','.join(['base'] + [m for m in modules if m != 'base']))
except Exception:
    print('base')
" 2>/dev/null || echo "base")
    INIT_MODULES="$YAML_INSTALL"
  fi
  odoo "${COMMON_ARGS[@]}" -i "$INIT_MODULES" --without-demo=all --stop-after-init
fi

if [ -n "${ODOO_MODULES:-}" ]; then
  echo "runcify-entrypoint: updating modules: $ODOO_MODULES"
  odoo "${COMMON_ARGS[@]}" -u "$ODOO_MODULES" --stop-after-init
fi

echo "runcify-entrypoint: starting Odoo."
exec odoo "${COMMON_ARGS[@]}" "$@"
