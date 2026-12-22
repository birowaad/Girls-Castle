"""ICE (STUN/TURN) server list for the built-in voice rooms."""
import base64
import hashlib
import hmac
import json
import secrets
import time
import urllib.request

from flask import current_app

_cache = {"until": 0, "servers": None}
STUN = {"urls": ["stun:stun.cloudflare.com:3478", "stun:stun.l.google.com:19302"]}


def _cloudflare(key_id, token):
    req = urllib.request.Request(
        f"https://rtc.live.cloudflare.com/v1/turn/keys/{key_id}/credentials/generate-ice-servers",
        data=json.dumps({"ttl": 86400}).encode(), method="POST",
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=6) as r:
        data = json.loads(r.read().decode())
    servers = data.get("iceServers") or []
    if isinstance(servers, dict):
        servers = [servers]
    out = []
    for s in servers:
        urls = s.get("urls") or []
        if isinstance(urls, str):
            urls = [urls]
        urls = [u for u in urls if ":53?" not in u]  # port 53 is blocked by browsers and only slows the connection
        if urls:
            out.append({k: v for k, v in {"urls": urls, "username": s.get("username"),
                                           "credential": s.get("credential")}.items() if v})
    return out


def _own_relay(cfg):
    """Our own relay (deploy/setup-turn.sh): coturn accepts logins signed with the shared TURN_SECRET. Each call to
    /join gets a new one that expires after a day, so nothing reusable is left in a page."""
    urls = [u.strip() for u in (cfg.get("TURN_URLS") or "").split(",") if u.strip()]
    if not urls:
        return None
    if cfg.get("TURN_SECRET"):
        username = f"{int(time.time()) + 86400}:{secrets.token_hex(4)}"
        digest = hmac.new(cfg["TURN_SECRET"].encode(), username.encode(), hashlib.sha1).digest()
        return {"urls": urls, "username": username, "credential": base64.b64encode(digest).decode()}
    if cfg.get("TURN_USERNAME") and cfg.get("TURN_CREDENTIAL"):
        return {"urls": urls, "username": cfg["TURN_USERNAME"], "credential": cfg["TURN_CREDENTIAL"]}
    return None


def ice_servers():
    cfg = current_app.config
    now = time.time()
    if cfg.get("TURN_KEY_ID") and cfg.get("TURN_KEY_API_TOKEN"):
        if _cache["until"] <= now:
            try:
                servers = _cloudflare(cfg["TURN_KEY_ID"], cfg["TURN_KEY_API_TOKEN"]) or None
                _cache.update(servers=servers, until=now + 12 * 3600)  # credentials live 24h
            except Exception as exc:  # network problem: use our own relay or STUN, retry in 2 minutes
                current_app.logger.warning("TURN credentials failed: %s", exc)
                _cache.update(servers=None, until=now + 120)
        if _cache["servers"]:
            return _cache["servers"]
    relay = _own_relay(cfg)
    return [STUN, relay] if relay else [STUN]
