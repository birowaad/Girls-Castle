"""Sign in with Google (OpenID Connect, authorization-code flow).

The browser never sees the client secret: Google sends a one-time code to our callback, and the server swaps it
for the member's verified email and Google id. New members then finish sign-up on our own page, where the
women-only and age confirmations are required as in the normal form."""
import json
import secrets
import urllib.error
import urllib.parse
import urllib.request

from flask import current_app, url_for

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
USERINFO_URL = "https://openidconnect.googleapis.com/v1/userinfo"


class GoogleError(Exception):
    pass


def enabled():
    cfg = current_app.config
    return bool(cfg.get("GOOGLE_CLIENT_ID") and cfg.get("GOOGLE_CLIENT_SECRET"))


def redirect_uri():
    import os
    base = (current_app.config.get("SITE_URL") or os.environ.get("RENDER_EXTERNAL_URL") or "").rstrip("/")
    path = url_for("auth.google_callback")
    return base + path if base else url_for("auth.google_callback", _external=True)


def auth_url(state, nonce, lang="en"):
    q = {"client_id": current_app.config["GOOGLE_CLIENT_ID"], "redirect_uri": redirect_uri(),
         "response_type": "code", "scope": "openid email profile", "state": state, "nonce": nonce,
         "prompt": "select_account", "hl": lang}
    return AUTH_URL + "?" + urllib.parse.urlencode(q)


def _http(url, data=None, headers=None):
    body = urllib.parse.urlencode(data).encode() if data is not None else None
    req = urllib.request.Request(url, data=body, headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return json.loads(r.read().decode())
    except (urllib.error.URLError, ValueError, TimeoutError) as exc:
        raise GoogleError(str(exc)) from exc


def fetch_identity(code):
    """Swap the one-time code for the account's id, email, and name. Only verified emails are accepted."""
    tok = _http(TOKEN_URL, {"code": code, "client_id": current_app.config["GOOGLE_CLIENT_ID"],
                            "client_secret": current_app.config["GOOGLE_CLIENT_SECRET"],
                            "redirect_uri": redirect_uri(), "grant_type": "authorization_code"})
    access = tok.get("access_token")
    if not access:
        raise GoogleError("no access token")
    info = _http(USERINFO_URL, headers={"Authorization": f"Bearer {access}"})
    if not info.get("sub") or not info.get("email") or info.get("email_verified") not in (True, "true"):
        raise GoogleError("unverified")
    return {"sub": str(info["sub"]), "email": info["email"].strip().lower(),
            "name": (info.get("name") or "").strip()[:120]}


def new_state():
    return secrets.token_urlsafe(24)
