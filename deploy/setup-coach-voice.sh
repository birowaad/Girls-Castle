#!/usr/bin/env bash
# The speaking coach's own ears and voice on the site's server: speech recognition (Parakeet, NVIDIA, CC BY 4.0) and a
# warm female voice (Kokoro, Apache 2.0). Free, no key needed. Run as root on the server, once:
#   bash /srv/girls-castle/repo/deploy/setup-coach-voice.sh
# Takes 5-10 minutes (downloads about 900 MB). Safe to run again. After it, choose who uses it on the site:
# Admin > Members & assessment > Speaking coach's voice (it starts with the team only).
#
# To switch it off: choose "Nobody" on that page. To remove it: systemctl disable --now coach-voice
set -euo pipefail

BASE=/srv/girls-castle
VOICE="$BASE/voice"
SRC="$BASE/repo/deploy/coach-voice"
ENV_FILE=/etc/girls-castle/env
URL=http://127.0.0.1:8010
RELEASES=https://github.com/k2-fsa/sherpa-onnx/releases/download

say() { printf '\n\033[1;35m==> %s\033[0m\n' "$*"; }

[ "$(id -u)" = 0 ] || { echo "Run as root (sudo bash setup-coach-voice.sh)"; exit 1; }
[ -f "$ENV_FILE" ] || { echo "$ENV_FILE not found: run setup-server.sh first."; exit 1; }
MEM_MB="$(awk '/^MemTotal/ {print int($2/1024)}' /proc/meminfo)"
[ "$MEM_MB" -ge 5500 ] || { echo "This needs a server with 8 GB of memory (KVM 2); this one has $MEM_MB MB. Nothing was changed."; exit 1; }
FREE_MB="$(df -Pm "$BASE" | awk 'NR==2 {print $4}')"
[ "$FREE_MB" -ge 4000 ] || { echo "This needs 4 GB of free disk; there are $FREE_MB MB. Nothing was changed."; exit 1; }

say "1/5 Tools"
export DEBIAN_FRONTEND=noninteractive
if ! command -v ffmpeg >/dev/null || ! command -v bzip2 >/dev/null; then apt-get update -y; apt-get install -y ffmpeg bzip2; fi
install -d -o castle -g castle "$VOICE" "$VOICE/models"
[ -x "$VOICE/venv/bin/pip" ] || sudo -u castle python3 -m venv "$VOICE/venv"
cd "$VOICE"
sudo -u castle "$VOICE/venv/bin/pip" install -q --no-cache-dir -r "$SRC/requirements.txt"
sudo -u castle "$VOICE/venv/bin/pip" install -q --no-cache-dir --no-deps misaki==0.9.4     # its extras pull in PyTorch (5 GB)

say "2/5 Models (about 900 MB)"
# fetch NAME ADDRESS SHA256: download, check it is exactly the file we tested, unpack to models/NAME.
fetch() {
    local dir="$VOICE/models/$1" tmp
    if [ "$(cat "$dir/.sha256" 2>/dev/null || true)" = "$3" ]; then echo "$1: already there"; return; fi
    tmp="$(sudo -u castle mktemp -d "$VOICE/models/.new-XXXXXX")"
    sudo -u castle curl -fL --retry 5 --retry-delay 5 --progress-bar -o "$tmp/model.tar.bz2" "$2"
    echo "$3  $tmp/model.tar.bz2" | sha256sum -c --quiet - || { rm -rf "$tmp"; echo "$1: the download is damaged. Run the script again."; exit 1; }
    sudo -u castle mkdir "$tmp/out"
    sudo -u castle tar -xjf "$tmp/model.tar.bz2" -C "$tmp/out" --strip-components=1 --no-same-owner
    echo "$3" | sudo -u castle tee "$tmp/out/.sha256" >/dev/null
    rm -rf "$dir"
    mv "$tmp/out" "$dir"
    rm -rf "$tmp"
    echo "$1: ready"
}
fetch parakeet "$RELEASES/asr-models/sherpa-onnx-nemo-parakeet-tdt-0.6b-v3-int8.tar.bz2" \
    45894326b0394a80b928be7f80dad937e94275acd0ebbd8de356c95f4d539f9d
fetch kokoro "$RELEASES/tts-models/kokoro-multi-lang-v1_0.tar.bz2" \
    554078e536e7f426be00f3bda601307dbc26b3baa3607af962abe61fe167c25c

say "3/5 Starting the service"
install -m 644 "$SRC/coach-voice.service" /etc/systemd/system/coach-voice.service
systemctl daemon-reload
systemctl enable coach-voice >/dev/null 2>&1
systemctl restart coach-voice
for _ in $(seq 1 40); do
    curl -fsS -o /dev/null "$URL/health" 2>/dev/null && break
    sleep 3
done

say "4/5 Test: it says a sentence, then listens to itself"
TEST="$(mktemp -d)"; trap 'rm -rf "$TEST"' EXIT
heard=""
if curl -fsS -o "$TEST/a.mp3" -H 'Content-Type: application/json' \
        -d '{"text": "Good morning. I would like a cup of tea.", "voice": "af_heart"}' "$URL/tts"; then
    heard="$(curl -fsS --data-binary "@$TEST/a.mp3" -H 'Content-Type: application/octet-stream' "$URL/stt" || true)"
fi
echo "It heard: $heard"
if ! grep -qi "cup of tea" <<<"$heard"; then
    echo "The voice service did not pass the test; the site was left unchanged. Last log lines:"
    journalctl -u coach-voice -n 30 --no-pager || true
    exit 1
fi

say "5/5 Connecting the site to it"
# Rewritten in place (not with sed -i), so the file keeps its owner and permissions.
rest="$(grep -v '^COACH_VOICE_URL=' "$ENV_FILE")"
printf '%s\n%s\n' "$rest" "COACH_VOICE_URL=$URL" > "$ENV_FILE"
systemctl restart girls-castle

echo
echo "COACH VOICE READY. Only the team hears it for now. Try it at /coach/ on the site, then open"
echo "Admin > Members & assessment > Speaking coach's voice and choose \"Every member\" when you are happy with it."
