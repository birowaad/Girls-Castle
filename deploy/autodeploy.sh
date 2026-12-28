#!/usr/bin/env bash
# Installed as castle-autodeploy and run every 2 minutes by castle-autodeploy.timer: when a newer commit of main
# has passed the "Tests" workflow on GitHub, put it live with castle-deploy. The server only reads the public
# repository, so GitHub holds no key to the server.
# A commit that fails to go live is not tried again by itself: fix it with a new merge, or run castle-deploy.
set -euo pipefail

BASE=/srv/girls-castle
STATE=/var/lib/castle-autodeploy
RUNS="https://api.github.com/repos/birowaad/Girls-Castle/actions/workflows/tests.yml/runs?branch=main&event=push&status=success&per_page=1"

repo() { sudo -u castle git -C "$BASE/repo" "$@"; }

main() {
    cd /tmp
    mkdir -p "$STATE"
    repo fetch -q origin main
    local live tested
    live="$(repo rev-parse HEAD)"
    [ "$live" != "$(repo rev-parse origin/main)" ] || return 0          # nothing new
    tested="$(curl -fsS --max-time 30 --retry 2 "$RUNS" \
        | python3 -c 'import json,sys; r=json.load(sys.stdin)["workflow_runs"]; print(r[0]["head_sha"] if r else "")')"
    [[ "$tested" =~ ^[0-9a-f]{40}$ ]] || return 0
    [ "$tested" != "$live" ] || return 0                                # the new one is still being tested, or failed
    repo merge-base --is-ancestor "$tested" origin/main || return 0     # not part of main
    repo merge-base --is-ancestor "$live" "$tested" || return 0         # never go back to an older version
    [ "$tested" != "$(cat "$STATE/failed" 2>/dev/null || true)" ] || return 0
    echo "Tests passed on ${tested:0:7}: updating the site."
    if ! /usr/local/bin/castle-deploy "$tested"; then
        echo "$tested" > "$STATE/failed"
        echo "Not trying ${tested:0:7} again."
        return 1
    fi
    rm -f "$STATE/failed"
}
main "$@"
exit
