"""Tiny client for the Cloudflare Realtime SFU API. The app secret never leaves the server."""
import json
import urllib.error
import urllib.request

from flask import current_app


class SfuError(Exception):
    pass


def enabled():
    c = current_app.config
    return bool(c.get("SFU_APP_ID") and c.get("SFU_APP_SECRET"))


def call(method, path, body=None, timeout=10):
    c = current_app.config
    url = f"{c['SFU_API_BASE'].rstrip('/')}/apps/{c['SFU_APP_ID']}{path}"
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method, headers={
        "Authorization": f"Bearer {c['SFU_APP_SECRET']}", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            out = json.loads(r.read().decode() or "{}")
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode(errors="ignore")[:300]
        raise SfuError(f"{exc.code} {detail}") from exc
    except (urllib.error.URLError, TimeoutError, ValueError) as exc:
        raise SfuError(str(exc)) from exc
    if out.get("errorCode"):
        raise SfuError(f"{out.get('errorCode')} {out.get('errorDescription', '')}")
    return out


def new_session():
    sid = call("POST", "/sessions/new").get("sessionId")
    if not sid:
        raise SfuError("no sessionId")
    return sid
