"""Tiny Telegram Bot API client (no extra packages). Used only for session reminders."""
import hashlib
import hmac
import json
import os
import urllib.request

from flask import current_app

API = "https://api.telegram.org/bot{token}/{method}"


def enabled():
    return bool(current_app.config.get("TELEGRAM_BOT_TOKEN") and current_app.config.get("TELEGRAM_BOT_USERNAME"))


def webhook_secret():
    """Secret Telegram sends back in a header, so nobody else can post fake updates to our webhook."""
    key = current_app.config["SECRET_KEY"].encode()
    return hmac.new(key, b"telegram-webhook", hashlib.sha256).hexdigest()[:48]


def call(method, payload, timeout=8):
    token = current_app.config["TELEGRAM_BOT_TOKEN"]
    req = urllib.request.Request(API.format(token=token, method=method), data=json.dumps(payload).encode(),
                                 headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode())


def send(chat_id, text, button=None, rows=None):
    """Send a message with an optional link button, or `rows` of (label, link or callback data) buttons; returns True on success. Never raises (a failed reminder must not break the site)."""
    payload = {"chat_id": chat_id, "text": text, "parse_mode": "HTML", "disable_web_page_preview": True}
    if button:
        payload["reply_markup"] = {"inline_keyboard": [[{"text": button[0], "url": button[1]}]]}
    elif rows:
        payload["reply_markup"] = {"inline_keyboard": [
            [{"text": label, "url" if target.startswith(("https://", "http://")) else "callback_data": target}
             for label, target in row] for row in rows]}
    try:
        return bool(call("sendMessage", payload).get("ok"))
    except Exception as exc:  # network error, blocked bot, wrong token…
        current_app.logger.warning("Telegram send failed: %s", exc)
        return False


def answered(callback_id):
    """Stop the little clock on a pressed button. Never raises."""
    try:
        call("answerCallbackQuery", {"callback_query_id": callback_id})
    except Exception as exc:
        current_app.logger.warning("Telegram answerCallbackQuery failed: %s", exc)


def site_url():
    return (current_app.config.get("SITE_URL") or os.environ.get("RENDER_EXTERNAL_URL") or "").rstrip("/")


def set_webhook():
    url = site_url()
    if not url.startswith("https://"):
        return False
    try:
        res = call("setWebhook", {"url": f"{url}/telegram/webhook", "secret_token": webhook_secret(),
                                  "allowed_updates": ["message", "callback_query"], "drop_pending_updates": False})
        return bool(res.get("ok"))
    except Exception as exc:
        current_app.logger.warning("Telegram setWebhook failed: %s", exc)
        return False
