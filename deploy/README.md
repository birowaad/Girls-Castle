# Running Girls' Castle on a VPS (Hostinger KVM 2, Ubuntu 24.04)

Step-by-step Arabic guide (buying the server, setup, moving from Render, backups): [HOSTINGER-GUIDE-ar.md](HOSTINGER-GUIDE-ar.md).

| File | What it does |
|---|---|
| `setup-server.sh` | One-time setup of a fresh server: PostgreSQL, Python, gunicorn (systemd), nginx, firewall, security updates, nightly backups. Safe to re-run. |
| `setup-turn.sh` | Voice relay (coturn) so voice rooms connect between different networks. Run once after certbot; safe to re-run. |
| `setup-coach-voice.sh` | The speaking coach's own speech recognition (Parakeet) and female voice (Kokoro) on this server, free. Also turns weekly summaries into text for the first mark (Admin > Courses > First mark for summaries), which needs `set-coach-ai.sh` too. Needs KVM 2 (8 GB). Run once; safe to re-run. Starts with the team only: Admin > Speaking coach's voice. |
| `set-coach-ai.sh` | Connects the coach to Gemma 4 on Cloudflare Workers AI (free daily allowance); asks for the Account ID and token. |
| `coach-voice/` | The voice service itself (`server.py`) and its systemd unit. |
| `import-from-render.sh` | Copies the whole Render database into the server's database (`pg_dump` → `pg_restore`). |
| `deploy.sh` | Updates the site to the latest `main` without cutting members off; puts the previous version back if the new one fails (installed as `castle-deploy`). |
| `autodeploy.sh`, `castle-autodeploy.service`, `.timer` | Automatic updates: every 2 minutes, if a newer commit of `main` has passed the Tests workflow, runs `castle-deploy` for it. Installed and turned on by `deploy.sh`. `.github/workflows/deploy.yml` then checks that the version is live and fails (GitHub emails) if not. |
| `backup.sh` | Nightly database dump + weekly uploaded-files archive in `/srv/girls-castle/backups` (installed as `castle-backup`). |
| `castle-flask` | Runs `flask …` commands for the live site as the app user. |
| `girls-castle.service`, `nginx-girls-castle.conf` | systemd unit and nginx site. |

Layout on the server: code `/srv/girls-castle/repo`, virtualenv `/srv/girls-castle/venv`,
uploaded files `/srv/girls-castle/data/uploads`, backups `/srv/girls-castle/backups`,
settings `/etc/girls-castle/env` (linked as `girls_castle/.env`).

Everyday commands (as root):

```
systemctl status girls-castle          # is it running?
journalctl -u girls-castle -f          # live logs
nano /etc/girls-castle/env && systemctl restart girls-castle   # change a setting
castle-deploy                          # update to latest main now, without waiting for the tests
journalctl -u castle-autodeploy -n 50  # what the automatic updates did
systemctl disable --now castle-autodeploy.timer   # pause automatic updates (enable --now to resume)
castle-backup --files                  # backup now (database + files)
```

HTTPS: `certbot --nginx -d girls-castle.com -d www.girls-castle.com --redirect` once DNS points at the server.
