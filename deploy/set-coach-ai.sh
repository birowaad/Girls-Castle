#!/usr/bin/env bash
# Connect the speaking coach to Gemma 4 on Cloudflare Workers AI (free daily allowance). Run as root on the server:
#   bash /srv/girls-castle/repo/deploy/set-coach-ai.sh
# It asks for the two values from the Cloudflare dashboard (Workers AI > Use REST API), tries them, and saves them only
# if the model answers. The token is not shown while you paste it.
set -euo pipefail

ENV_FILE=/etc/girls-castle/env
MODEL="@cf/google/gemma-4-26b-a4b-it"
[ "$(id -u)" = 0 ] || { echo "Run as root (sudo bash set-coach-ai.sh)"; exit 1; }
[ -f "$ENV_FILE" ] || { echo "$ENV_FILE not found: run setup-server.sh first."; exit 1; }

# Some browser terminals add invisible marks around pasted text (ESC[200~ ... ESC[201~): keep only the value itself.
clean() { sed -e 's/\x1b\[20[01]~//g' -e 's/\^\[\[20[01]~//g' | tr -cd 'A-Za-z0-9_-'; }
printf 'Account ID, then Enter: '; read -r ACCOUNT; ACCOUNT="$(printf '%s' "$ACCOUNT" | clean)"
printf 'API token (nothing will show), then Enter: '; read -rs TOKEN; echo; TOKEN="$(printf '%s' "$TOKEN" | clean)"
[[ "$ACCOUNT" =~ ^[0-9a-f]{32}$ ]] || { echo "The Account ID should be 32 letters and digits. Nothing was changed."; exit 1; }
[ "${#TOKEN}" -ge 30 ] || { echo "The token looks too short. Nothing was changed."; exit 1; }

echo "Asking the model…"
umask 077
WORK="$(mktemp -d)"; trap 'rm -rf "$WORK"' EXIT
printf 'header = "Authorization: Bearer %s"\n' "$TOKEN" > "$WORK/auth"       # not on the command line, where others could read it
CODE="$(curl -sS -m 60 -o "$WORK/answer" -w '%{http_code}' -K "$WORK/auth" -H 'Content-Type: application/json' \
    -d "{\"model\": \"$MODEL\", \"max_completion_tokens\": 60, \"chat_template_kwargs\": {\"enable_thinking\": false}, \"messages\": [{\"role\": \"user\", \"content\": \"Say hello to an English student in one short sentence.\"}]}" \
    "https://api.cloudflare.com/client/v4/accounts/$ACCOUNT/ai/v1/chat/completions" || true)"
if [ "$CODE" != 200 ]; then
    echo "Cloudflare refused (code $CODE). Nothing was changed. Its answer:"; head -c 400 "$WORK/answer" 2>/dev/null || true; echo
    exit 1
fi
python3 -c 'import json,sys; print("The model says:", json.load(open(sys.argv[1]))["choices"][0]["message"]["content"])' "$WORK/answer" \
    || { echo "The answer was not understood. Nothing was changed."; exit 1; }

rest="$(grep -v -e '^CLOUDFLARE_ACCOUNT_ID=' -e '^CLOUDFLARE_AI_TOKEN=' "$ENV_FILE")"
printf '%s\nCLOUDFLARE_ACCOUNT_ID=%s\nCLOUDFLARE_AI_TOKEN=%s\n' "$rest" "$ACCOUNT" "$TOKEN" > "$ENV_FILE"
systemctl restart girls-castle
echo "SAVED. The coach now answers with Gemma 4 on Cloudflare, and OpenRouter takes over when the daily allowance is used up."
