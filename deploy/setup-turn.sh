#!/usr/bin/env bash
# Voice relay (TURN, coturn) on the site's own server, so voice rooms connect between different networks.
# Without it two members on different networks can both stay on "connecting…".
# Run as root on the server:  bash /srv/girls-castle/repo/deploy/setup-turn.sh
# Safe to run again (keeps the same secret). Run it again after certbot if there was no HTTPS certificate yet.
#
# Options (environment variables): DOMAIN (default girls-castle.com), PUBLIC_IP (default: found automatically).
set -euo pipefail

DOMAIN="${DOMAIN:-girls-castle.com}"
ENV_FILE=/etc/girls-castle/env
CONF=/etc/turnserver.conf
CERT_DIR=/etc/coturn/certs
HOOK=/etc/letsencrypt/renewal-hooks/deploy/castle-turn
MIN_PORT=50000 MAX_PORT=59999

say() { printf '\n\033[1;35m==> %s\033[0m\n' "$*"; }

[ "$(id -u)" = 0 ] || { echo "Run as root (sudo bash setup-turn.sh)"; exit 1; }
[ -f "$ENV_FILE" ] || { echo "$ENV_FILE not found: run setup-server.sh first."; exit 1; }
PUBLIC_IP="${PUBLIC_IP:-$(ip -4 route get 1.1.1.1 | sed -n 's/.* src \([0-9.]*\).*/\1/p')}"
if ! [[ "$PUBLIC_IP" =~ ^[0-9]+(\.[0-9]+){3}$ ]] || [[ "$PUBLIC_IP" =~ ^(10|127|192\.168|172\.(1[6-9]|2[0-9]|3[01])|100\.(6[4-9]|[7-9][0-9]|1[01][0-9]|12[0-7]))\. ]]; then
    echo "This server's public address was not found (got: '$PUBLIC_IP'). Run: PUBLIC_IP=x.x.x.x bash setup-turn.sh"; exit 1
fi

say "1/4 Installing coturn"
export DEBIAN_FRONTEND=noninteractive
command -v turnserver >/dev/null || { apt-get update -y; apt-get install -y coturn; }

say "2/4 Settings ($PUBLIC_IP)"
SECRET="$(sed -n 's/^TURN_SECRET=//p' "$ENV_FILE" | tail -n 1)"
[ -n "$SECRET" ] || SECRET="$(openssl rand -hex 32)"
URLS="turn:$PUBLIC_IP:3478?transport=udp,turn:$PUBLIC_IP:3478?transport=tcp"

# coturn runs as its own user and cannot read Let's Encrypt's folder: certbot copies each renewed certificate for it.
install -d -m 750 -o root -g turnserver "$CERT_DIR"
install -d "$(dirname "$HOOK")"
cat > "$HOOK" <<EOF
#!/usr/bin/env bash
# Written by deploy/setup-turn.sh: gives the voice relay the renewed certificate (without dropping calls).
set -e
live=/etc/letsencrypt/live/$DOMAIN
[ -f "\$live/fullchain.pem" ] || exit 0
install -m 640 -o root -g turnserver "\$live/fullchain.pem" "\$live/privkey.pem" $CERT_DIR/
systemctl kill -s SIGUSR2 coturn 2>/dev/null || true
EOF
chmod 755 "$HOOK"
"$HOOK"
TLS="no-tls"
if [ -f "$CERT_DIR/fullchain.pem" ]; then
    TLS="tls-listening-port=5349
cert=$CERT_DIR/fullchain.pem
pkey=$CERT_DIR/privkey.pem"
    URLS="$URLS,turns:$DOMAIN:5349?transport=tcp"
else
    echo "(no HTTPS certificate for $DOMAIN yet: run this script again after certbot)"
fi

umask 077
cat > "$CONF" <<EOF
# Written by deploy/setup-turn.sh (changes here are lost when it runs again).
listening-ip=$PUBLIC_IP
relay-ip=$PUBLIC_IP
listening-port=3478
min-port=$MIN_PORT
max-port=$MAX_PORT
$TLS
realm=$DOMAIN
fingerprint
# Only logins signed by the site (app/voice/ice.py) are accepted; they expire after a day.
use-auth-secret
static-auth-secret=$SECRET
user-quota=100
total-quota=2000
stale-nonce=600
no-cli
no-dtls
no-software-attribute
syslog
# The relay may only reach other phones, never this server's inside or private networks.
no-tcp-relay
no-multicast-peers
denied-peer-ip=0.0.0.0-0.255.255.255
denied-peer-ip=10.0.0.0-10.255.255.255
denied-peer-ip=100.64.0.0-100.127.255.255
denied-peer-ip=127.0.0.0-127.255.255.255
denied-peer-ip=169.254.0.0-169.254.255.255
denied-peer-ip=172.16.0.0-172.31.255.255
denied-peer-ip=192.168.0.0-192.168.255.255
denied-peer-ip=::1
denied-peer-ip=fc00::-fdff:ffff:ffff:ffff:ffff:ffff:ffff:ffff
denied-peer-ip=fe80::-febf:ffff:ffff:ffff:ffff:ffff:ffff:ffff
EOF
chown root:turnserver "$CONF"
chmod 640 "$CONF"

ufw allow 3478 >/dev/null
ufw allow 5349/tcp >/dev/null
ufw allow "$MIN_PORT:$MAX_PORT/udp" >/dev/null
systemctl enable coturn >/dev/null 2>&1
systemctl restart coturn

say "3/4 Testing the relay"
ok=0
for _ in 1 2 3 4 5; do
    sleep 2
    result="$(turnutils_uclient -y -u castle-check -W "$SECRET" -m 1 -n 20 "$PUBLIC_IP" 2>&1 || true)"
    # the sound came back (a few lost packets are fine)
    if grep -qE "Total lost packets [0-9]+ \([0-4]?[0-9]\." <<<"$result"; then ok=1; break; fi
done
if [ "$ok" != 1 ]; then
    echo "The relay did not answer; the site was left unchanged. Last log lines:"
    journalctl -u coturn -n 30 --no-pager || true
    exit 1
fi

say "4/4 Connecting the site to it"
# Rewritten in place (not with sed -i), so the file keeps its owner and permissions.
set_env() {
    local rest; rest="$(grep -v "^$1=" "$ENV_FILE")"
    printf '%s\n%s=%s\n' "$rest" "$1" "$2" > "$ENV_FILE"
}
set_env TURN_URLS "$URLS"
set_env TURN_SECRET "$SECRET"
systemctl restart girls-castle

echo
echo "VOICE RELAY READY. Try a call between two phones on different networks (one on Wi-Fi, one on mobile data)."
echo "If a firewall is on in Hostinger (hPanel > Security > Firewall), allow there: 3478 TCP+UDP, 5349 TCP, $MIN_PORT-$MAX_PORT UDP."
