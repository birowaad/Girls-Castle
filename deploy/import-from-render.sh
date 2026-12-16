#!/usr/bin/env bash
# Copy the whole database from Render into this server's database (replaces what is here).
#   bash /srv/girls-castle/repo/deploy/import-from-render.sh 'postgresql://...render.com/...'
# Use Render > girls-castle-db > Connect > "External Database URL". Put it in single quotes.
set -euo pipefail
SRC="${1:?Give the Render External Database URL in single quotes}"
DUMP="/srv/girls-castle/backups/render-$(date -u +%Y-%m-%d_%H%M).dump"
[ "$(id -u)" = 0 ] || { echo "Run as root"; exit 1; }
cd /tmp

echo "==> Downloading the database from Render (may take a minute)"
sudo -u castle pg_dump --format=custom --no-owner --no-acl -d "$SRC" -f "$DUMP"
echo "    saved $DUMP ($(du -h "$DUMP" | cut -f1))"

echo "==> Stopping the site here and replacing the local database"
systemctl stop girls-castle
sudo -u postgres dropdb --if-exists girls_castle
sudo -u postgres createdb -O castle girls_castle
sudo -u castle pg_restore --no-owner --no-acl -d girls_castle "$DUMP" || echo "(pg_restore warnings above are usually harmless)"

echo "==> Bringing tables up to date and starting the site"
castle-flask db upgrade
castle-flask init-roles
systemctl start girls-castle
sleep 4
sudo -u castle psql -d girls_castle -tAc "SELECT 'members: ' || count(*) FROM users" 2>/dev/null || true
curl -fsS -H "Host: ${DOMAIN:-girls-castle.com}" http://127.0.0.1/healthz && echo && echo "Done."
