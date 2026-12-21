#!/usr/bin/env bash
# One-time setup of a fresh Ubuntu 24.04 server (e.g. Hostinger KVM 2) for Girls' Castle.
# Run as root:
#   curl -fsSL https://raw.githubusercontent.com/birowaad/Girls-Castle/main/deploy/setup-server.sh -o setup.sh
#   bash setup.sh
# Safe to run again: it skips what is already done and never overwrites /etc/girls-castle/env.
#
# Options (environment variables): DOMAIN (default girls-castle.com), BRANCH (default main).
set -euo pipefail

DOMAIN="${DOMAIN:-girls-castle.com}"
BRANCH="${BRANCH:-main}"
REPO_URL="https://github.com/birowaad/Girls-Castle.git"
BASE=/srv/girls-castle
APP="$BASE/repo/girls_castle"
ENV_FILE=/etc/girls-castle/env

say() { printf '\n\033[1;35m==> %s\033[0m\n' "$*"; }

[ "$(id -u)" = 0 ] || { echo "Run as root (sudo bash setup.sh)"; exit 1; }
export DEBIAN_FRONTEND=noninteractive

say "1/9 System updates and basic tools"
apt-get update -y
apt-get upgrade -y
apt-get install -y git curl ca-certificates gnupg nginx python3 python3-venv python3-pip \
    ufw fail2ban certbot python3-certbot-nginx unattended-upgrades
timedatectl set-timezone UTC || true
# 2 GB swap: a safety net for memory peaks (big PDF uploads), most useful on the 4 GB KVM 1 plan.
if ! swapon --show | grep -q . && [ ! -f /swapfile ]; then
    fallocate -l 2G /swapfile && chmod 600 /swapfile && mkswap /swapfile >/dev/null && swapon /swapfile \
        && echo "/swapfile none swap sw 0 0" >> /etc/fstab || echo "(swap not added; fine)"
fi

say "2/9 PostgreSQL (latest, from the official PostgreSQL repository)"
if [ ! -f /etc/apt/sources.list.d/pgdg.list ]; then
    install -d /usr/share/postgresql-common/pgdg
    curl -fsSL -o /usr/share/postgresql-common/pgdg/apt.postgresql.org.asc https://www.postgresql.org/media/keys/ACCC4CF8.asc
    echo "deb [signed-by=/usr/share/postgresql-common/pgdg/apt.postgresql.org.asc] https://apt.postgresql.org/pub/repos/apt $(. /etc/os-release; echo "$VERSION_CODENAME")-pgdg main" \
        > /etc/apt/sources.list.d/pgdg.list
    apt-get update -y
fi
apt-get install -y postgresql postgresql-client
systemctl enable --now postgresql

say "3/9 App user and folders"
id castle >/dev/null 2>&1 || useradd --system --create-home --home-dir /home/castle --shell /bin/bash castle
install -d -o castle -g castle "$BASE" "$BASE/data" "$BASE/data/uploads" "$BASE/backups"
install -d -m 750 -o root -g castle /etc/girls-castle

say "4/9 Code from GitHub ($BRANCH)"
if [ ! -d "$BASE/repo/.git" ]; then
    sudo -u castle git clone --branch "$BRANCH" "$REPO_URL" "$BASE/repo"
else
    sudo -u castle git -C "$BASE/repo" fetch origin "$BRANCH"
    sudo -u castle git -C "$BASE/repo" reset --hard "origin/$BRANCH"
fi
[ -d "$BASE/venv" ] || sudo -u castle python3 -m venv "$BASE/venv"
sudo -u castle "$BASE/venv/bin/pip" install -q --upgrade pip
sudo -u castle "$BASE/venv/bin/pip" install -q -r "$APP/requirements.txt"

say "5/9 Database and settings file"
if [ ! -f "$ENV_FILE" ]; then
    DB_PASS="$(openssl rand -hex 24)"
    sudo -u postgres psql -v ON_ERROR_STOP=1 -q <<SQL
DO \$\$ BEGIN
  IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'castle') THEN
    CREATE ROLE castle LOGIN PASSWORD '$DB_PASS';
  ELSE
    ALTER ROLE castle PASSWORD '$DB_PASS';
  END IF;
END \$\$;
SQL
    sudo -u postgres psql -tAc "SELECT 1 FROM pg_database WHERE datname='girls_castle'" | grep -q 1 \
        || sudo -u postgres createdb -O castle girls_castle
    cat > "$ENV_FILE" <<EOF
# Girls' Castle settings. Edit with:  nano /etc/girls-castle/env   then:  systemctl restart girls-castle
# One KEY=value per line, no spaces around "=". Copy the empty values from Render > girls-castle > Environment.

# --- Set by the setup script (keep) ---
DATABASE_URL=postgresql://castle:$DB_PASS@127.0.0.1:5432/girls_castle
UPLOAD_FOLDER=$BASE/data/uploads
PROXY_HOPS=1
SESSION_COOKIE_SECURE=true
SITE_URL=https://$DOMAIN
DEFAULT_LANGUAGE=ar
FOUNDING_UNTIL=2027-01-29
# 0 while Render is still live (no duplicate Telegram/email reminders). Set to 1 at the switch-over.
REMINDERS_ENABLED=0

# --- Copy from Render (SECRET_KEY too: it keeps members logged in and the Telegram bot working) ---
SECRET_KEY=$(openssl rand -hex 32)
ADMIN_EMAIL=
ADMIN_PASSWORD=
ANTHROPIC_API_KEY=
TELEGRAM_BOT_TOKEN=
TELEGRAM_BOT_USERNAME=
GOOGLE_CLIENT_ID=
GOOGLE_CLIENT_SECRET=
CONTACT_EMAIL=
TURNSTILE_SITE_KEY=
TURNSTILE_SECRET_KEY=
TURN_KEY_ID=
TURN_KEY_API_TOKEN=
SFU_APP_ID=
SFU_APP_SECRET=
R2_ACCOUNT_ID=
R2_ACCESS_KEY_ID=
R2_SECRET_ACCESS_KEY=
R2_BUCKET=
MAIL_SERVER=
MAIL_PORT=587
MAIL_USERNAME=
MAIL_PASSWORD=
MAIL_FROM=
OPENROUTER_API_KEY=
SUGGESTIONS_GITHUB_TOKEN=
# Only if Render has them: remove the "# " and paste the value (an empty value would replace the default)
# COACH_MODEL=
# SUGGESTIONS_GITHUB_REPO=
# TRAINER_CONTACT_URL=
# SUPPORT_CONTACT_URL=
EOF
    chown root:castle "$ENV_FILE"
    chmod 640 "$ENV_FILE"
else
    echo "Settings file already exists: left unchanged."
fi
# The app reads girls_castle/.env; point it at the settings file (git ignores .env).
ln -sfn "$ENV_FILE" "$APP/.env"

say "6/9 Database tables"
install -m 755 "$BASE/repo/deploy/castle-flask" /usr/local/bin/castle-flask
castle-flask db upgrade
castle-flask init-roles

say "7/9 Web server (gunicorn + nginx)"
install -m 644 "$BASE/repo/deploy/girls-castle.service" /etc/systemd/system/girls-castle.service
systemctl daemon-reload
systemctl enable girls-castle
systemctl restart girls-castle

{
    echo "# Cloudflare addresses: trust CF-Connecting-IP only from them (refreshed $(date -u +%F))."
    for list in ips-v4 ips-v6; do
        curl -fsSL "https://www.cloudflare.com/$list" 2>/dev/null | sed -n 's#^\([0-9a-fA-F:.]\+/[0-9]\+\)$#set_real_ip_from \1;#p' || true
    done
    echo "real_ip_header CF-Connecting-IP;"
} > /etc/nginx/snippets/cloudflare-realip.conf
if [ ! -f /etc/nginx/sites-available/girls-castle ]; then
    sed "s/DOMAIN_NAME/$DOMAIN/g" "$BASE/repo/deploy/nginx-girls-castle.conf" > /etc/nginx/sites-available/girls-castle
fi
ln -sfn /etc/nginx/sites-available/girls-castle /etc/nginx/sites-enabled/girls-castle
rm -f /etc/nginx/sites-enabled/default
nginx -t
systemctl reload nginx

say "8/9 Firewall, automatic security updates, nightly backups"
ufw allow OpenSSH >/dev/null
ufw allow 'Nginx Full' >/dev/null
ufw --force enable
systemctl enable --now fail2ban
dpkg-reconfigure -f noninteractive unattended-upgrades || true
install -m 755 "$BASE/repo/deploy/backup.sh" /usr/local/bin/castle-backup
install -m 755 "$BASE/repo/deploy/deploy.sh" /usr/local/bin/castle-deploy
echo "30 0 * * * root /usr/local/bin/castle-backup >> /var/log/castle-backup.log 2>&1" > /etc/cron.d/girls-castle-backup

say "9/9 Check"
sleep 4
if curl -fsS -H "Host: $DOMAIN" http://127.0.0.1/healthz; then
    echo
    echo "The site is running on this server. Next: fill in /etc/girls-castle/env, copy the data, switch DNS (see the guide)."
else
    echo "The site did not answer yet. See: journalctl -u girls-castle -n 50"
fi
