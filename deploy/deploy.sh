#!/usr/bin/env bash
# Update the live site to the latest main from GitHub. Run as root on the server: castle-deploy
# (The "Deploy" GitHub workflow runs it automatically after the tests pass on main.)
set -euo pipefail
main() {   # everything inside a function: bash reads it fully before git replaces this file
    local BASE=/srv/girls-castle BRANCH="${BRANCH:-main}"
    cd /tmp
    sudo -u castle git -C "$BASE/repo" fetch -q origin "$BRANCH"
    local OLD NEW
    OLD="$(sudo -u castle git -C "$BASE/repo" rev-parse --short HEAD)"
    sudo -u castle git -C "$BASE/repo" reset -q --hard "origin/$BRANCH"
    NEW="$(sudo -u castle git -C "$BASE/repo" rev-parse --short HEAD)"
    echo "Code: $OLD -> $NEW"
    sudo -u castle "$BASE/venv/bin/pip" install -q -r "$BASE/repo/girls_castle/requirements.txt"
    install -m 755 "$BASE/repo/deploy/castle-flask" /usr/local/bin/castle-flask
    install -m 755 "$BASE/repo/deploy/backup.sh" /usr/local/bin/castle-backup
    install -m 755 "$BASE/repo/deploy/deploy.sh" /usr/local/bin/castle-deploy
    castle-flask db upgrade
    castle-flask init-roles
    systemctl restart girls-castle
    # The coach's voice service (deploy/setup-coach-voice.sh), only where it is installed and only when it changed.
    if [ -f /etc/systemd/system/coach-voice.service ] \
        && ! sudo -u castle git -C "$BASE/repo" diff --quiet "$OLD" "$NEW" -- deploy/coach-voice; then
        sudo -u castle "$BASE/voice/venv/bin/pip" install -q --no-cache-dir -r "$BASE/repo/deploy/coach-voice/requirements.txt" || true
        install -m 644 "$BASE/repo/deploy/coach-voice/coach-voice.service" /etc/systemd/system/coach-voice.service
        systemctl daemon-reload
        systemctl restart coach-voice || true
    fi
    for i in 1 2 3 4 5 6 7 8 9 10; do
        sleep 3
        if curl -fsS -o /dev/null -H "Host: ${DOMAIN:-girls-castle.com}" http://127.0.0.1/healthz; then
            echo "Site is up on $NEW."; return 0
        fi
    done
    echo "Site did not come back. Last log lines:"; journalctl -u girls-castle -n 40 --no-pager
    echo "To go back: cd $BASE/repo && sudo -u castle git reset --hard $OLD && systemctl restart girls-castle"
    return 1
}
main "$@"
