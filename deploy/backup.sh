#!/usr/bin/env bash
# Nightly backup (cron, 00:30 UTC = 03:30 Riyadh): the database every night, uploaded files every Sunday.
# Kept in /srv/girls-castle/backups: 14 database copies, 4 file copies. Run by hand: castle-backup
set -euo pipefail
DIR=/srv/girls-castle/backups
STAMP="$(date -u +%Y-%m-%d_%H%M)"
cd /tmp
sudo -u castle pg_dump --format=custom --no-owner --no-acl -d girls_castle -f "$DIR/db-$STAMP.dump"
echo "$(date -u) database saved: $DIR/db-$STAMP.dump ($(du -h "$DIR/db-$STAMP.dump" | cut -f1))"
if [ "$(date -u +%u)" = 7 ] || [ "${1:-}" = "--files" ]; then
    tar -czf "$DIR/files-$STAMP.tar.gz" -C /srv/girls-castle/data uploads
    chown castle:castle "$DIR/files-$STAMP.tar.gz"
    echo "$(date -u) files saved: $DIR/files-$STAMP.tar.gz"
fi
ls -1t "$DIR"/db-*.dump 2>/dev/null | tail -n +15 | xargs -r rm -f
ls -1t "$DIR"/files-*.tar.gz 2>/dev/null | tail -n +5 | xargs -r rm -f
