#!/usr/bin/env bash
# Brings this installation up to date: a backup of the platform's own database, the newest code, new containers.
#
#   ./update.sh             update now
#   ./update.sh --nightly   update by itself every night at 03:40 (this user's crontab)
#   ./update.sh --manual    stop doing that
#
# Customer apps keep running. The console is away for a few seconds while its containers are replaced.
set -euo pipefail
cd "$(dirname "$0")"

LINE="40 3 * * * cd $(printf '%q' "$PWD") && ./update.sh >> update.log 2>&1 # runcify-update"
others() { crontab -l 2>/dev/null | grep -v '# runcify-update$' || true; }
case "${1:-}" in
  --nightly) { others; echo "$LINE"; } | crontab -; echo "It now updates every night at 03:40. See update.log. ./update.sh --manual stops this."; exit ;;
  --manual) others | crontab -; echo "It no longer updates by itself."; exit ;;
  "") ;;
  *) sed -n '2,8p' "$0"; exit 1 ;;
esac

[ -f .env ] || { echo "Not installed yet: run ./install.sh first." >&2; exit 1; }
git diff --quiet HEAD -- || { echo "Files here were changed by hand, so nothing was updated. Commit them to a branch of your own, or undo them (git status shows which)." >&2; exit 1; }
old=$(git rev-parse HEAD)
git fetch --quiet origin
new=$(git rev-parse '@{upstream}')
if [ "$old" = "$new" ]; then echo "$(date '+%F %T') Already up to date."; exit; fi

echo "$(date '+%F %T') Updating ${old:0:7} to ${new:0:7}"
docker compose -f docker-compose.prod.yml exec -T celery-worker python manage.py shell -c "from branding.tasks import run_platform_backup; run_platform_backup()" \
  || { echo "The backup before the update failed, so nothing was changed." >&2; exit 1; }
git merge --ff-only --quiet '@{upstream}'
if ! ./install.sh; then
  echo "The update did not start. Going back to the version before it." >&2
  git reset --quiet --keep "$old" && ./install.sh || true
  exit 1
fi
