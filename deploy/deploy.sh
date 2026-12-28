#!/usr/bin/env bash
# Update the live site from GitHub. Run as root on the server:
#   castle-deploy             the latest main
#   castle-deploy <commit>    one commit of main (what castle-autodeploy does after the tests pass)
# Members are not cut off: new workers take over while the old ones finish their requests, and voice calls run
# between the members' own browsers. If anything fails, the version that was live before is put back.
set -euo pipefail

BASE=/srv/girls-castle
APP="$BASE/repo/girls_castle"
OLD="" NEW="" APPLIED=""

as_castle() { sudo -u castle "$@"; }
repo() { sudo -u castle git -C "$BASE/repo" "$@"; }
write_revision() { as_castle tee "$APP/REVISION" >/dev/null <<<"$1"; }   # shown by /healthz

# Ask the app itself (gunicorn), not nginx: on port 80 nginx only answers with a redirect to https.
# Wait until the site answers with this version (while old workers finish, some answers still show the old one).
wait_for() {
    local body
    for _ in $(seq 1 25); do
        sleep 2
        body="$(curl -fsS --max-time 10 http://127.0.0.1:8000/healthz 2>/dev/null)" || continue
        if [ -z "$1" ] || [[ "$body" == *"$1"* ]]; then return 0; fi
    done
    return 1
}

go_back() {
    local rc=$?
    trap - EXIT
    set +e
    [ "$rc" = 0 ] && exit 0
    if [ -n "$OLD" ] && [ "$OLD" != "$NEW" ]; then
        echo "FAILED. Putting back ${OLD:0:7}."
        [ -n "$APPLIED" ] && journalctl -u girls-castle -n 40 --no-pager
        repo reset -q --hard "$OLD"
        write_revision "$OLD"
        as_castle "$BASE/venv/bin/pip" install -q -r "$APP/requirements.txt"
        if [ -n "$APPLIED" ]; then
            systemctl restart girls-castle
            if wait_for ""; then echo "The site is up again on ${OLD:0:7}."; else echo "THE SITE IS DOWN: journalctl -u girls-castle -n 50"; fi
        fi
    else
        echo "FAILED. See: journalctl -u girls-castle -n 50"
    fi
    exit "$rc"
}

main() {   # everything inside functions: bash reads the file fully before git replaces it
    cd /tmp
    exec 9>/run/castle-deploy.lock
    flock -w 900 9 || { echo "Another update is still running."; exit 1; }
    repo fetch -q origin "${BRANCH:-main}"
    OLD="$(repo rev-parse HEAD)"
    NEW="$(repo rev-parse "${1:-origin/${BRANCH:-main}}^{commit}")"
    trap go_back EXIT
    repo reset -q --hard "$NEW"
    echo "Code: ${OLD:0:7} -> ${NEW:0:7}"
    as_castle "$BASE/venv/bin/pip" install -q -r "$APP/requirements.txt"
    install -m 755 "$BASE/repo/deploy/castle-flask" /usr/local/bin/castle-flask
    install -m 755 "$BASE/repo/deploy/backup.sh" /usr/local/bin/castle-backup
    install -m 755 "$BASE/repo/deploy/deploy.sh" /usr/local/bin/castle-deploy
    castle-flask db upgrade
    castle-flask init-roles
    write_revision "$NEW"
    APPLIED=1
    # A reload keeps the site answering all along. New packages need a real restart (a few seconds).
    if systemctl is-active -q girls-castle && repo diff --quiet "$OLD" "$NEW" -- girls_castle/requirements.txt; then
        systemctl kill -s HUP --kill-whom=main girls-castle
    else
        systemctl restart girls-castle
    fi
    wait_for "$NEW" || { echo "The site did not come up on ${NEW:0:7}."; exit 1; }
    # The coach's voice service (deploy/setup-coach-voice.sh), only where it is installed and only when it changed.
    if [ -f /etc/systemd/system/coach-voice.service ] \
        && ! repo diff --quiet "$OLD" "$NEW" -- deploy/coach-voice; then
        as_castle "$BASE/voice/venv/bin/pip" install -q --no-cache-dir -r "$BASE/repo/deploy/coach-voice/requirements.txt" || true
        install -m 644 "$BASE/repo/deploy/coach-voice/coach-voice.service" /etc/systemd/system/coach-voice.service
        systemctl daemon-reload
        systemctl restart coach-voice || true
    fi
    # Automatic updates after each merge. Turned on once only, so a pause (deploy/README.md) stays a pause.
    install -m 755 "$BASE/repo/deploy/autodeploy.sh" /usr/local/bin/castle-autodeploy
    local first=1 unit
    [ -f /etc/systemd/system/castle-autodeploy.timer ] && first=""
    for unit in castle-autodeploy.service castle-autodeploy.timer; do
        install -m 644 "$BASE/repo/deploy/$unit" "/etc/systemd/system/$unit"
    done
    systemctl daemon-reload
    if [ -n "$first" ]; then systemctl enable -q --now castle-autodeploy.timer; echo "Automatic updates are on."; fi
    echo "Site is up on ${NEW:0:7}."
}
main "$@"
exit
