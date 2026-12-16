"""The team's Telegram group: remember groups the bot sees, create the topics with their pinned messages,
and post short alerts into the matching topic. Uses the same bot token as the member reminders."""
import threading
from datetime import timedelta

from flask import current_app

from ..extensions import db
from ..models import TeamGroup, TeamTopic
from ..models.base import utcnow
from . import bot
from .team_topics import TOPICS


def remember_group(chat):
    """Called by the webhook for every group message. Writes at most once an hour per group, or on a change."""
    if chat.get("type") not in ("group", "supergroup") or not chat.get("id"):
        return
    chat_id, title, is_forum = str(chat["id"]), (chat.get("title") or "")[:200], bool(chat.get("is_forum"))
    g = TeamGroup.query.filter_by(chat_id=chat_id).first()
    now = utcnow()
    if g and g.title == title and g.is_forum == is_forum and g.last_seen > now - timedelta(hours=1):
        return
    if not g:
        g = TeamGroup(chat_id=chat_id)
        db.session.add(g)
    g.title, g.is_forum, g.last_seen = title, is_forum, now
    db.session.commit()


def selected_group():
    return TeamGroup.query.filter_by(selected=True).first()


def select_group(group_id):
    TeamGroup.query.update({"selected": False})
    g = db.session.get(TeamGroup, group_id)
    if g:
        g.selected = True
    db.session.commit()
    return g


class TelegramError(Exception):
    pass


def _api(method, payload):
    try:
        res = bot.call(method, payload, timeout=15)
    except Exception as exc:  # urllib raises on 4xx: read Telegram's reason from the body when there is one
        body = getattr(exc, "read", None)
        reason = str(exc)
        if body:
            try:
                import json
                reason = json.loads(body().decode()).get("description") or reason
            except Exception:
                pass
        raise TelegramError(f"{method}: {reason}")
    if not res.get("ok"):
        raise TelegramError(f"{method}: {res.get('description') or 'failed'}")
    return res.get("result") or {}


def create_topics(group):
    """Create every missing topic, post its first message and pin it. Safe to press again: topics already
    made are skipped, so after an error (missing admin right…) fixing it and pressing again finishes the job.
    Returns (created, skipped, error_or_None)."""
    chat_id = group.chat_id
    done = {tp.key for tp in TeamTopic.query.filter_by(chat_id=chat_id)}
    created = skipped = 0
    try:
        for spec in TOPICS:
            if spec["key"] in done:
                skipped += 1
                continue
            if spec.get("general"):
                _api("editGeneralForumTopic", {"chat_id": chat_id, "name": spec["name"]})
                thread_id = None
            else:
                topic = _api("createForumTopic", {"chat_id": chat_id, "name": spec["name"], "icon_color": spec["color"]})
                thread_id = topic.get("message_thread_id")
            row = TeamTopic(chat_id=chat_id, key=spec["key"], thread_id=thread_id)
            db.session.add(row)
            db.session.commit()   # remember the topic at once, so a later failure never makes it twice
            msg = {"chat_id": chat_id, "text": spec["text"], "disable_web_page_preview": True}
            if thread_id:
                msg["message_thread_id"] = thread_id
            sent = _api("sendMessage", msg)
            row.message_id = sent.get("message_id")
            db.session.commit()
            if row.message_id:
                _api("pinChatMessage", {"chat_id": chat_id, "message_id": row.message_id, "disable_notification": True})
            if spec.get("closed") and thread_id:
                _api("closeForumTopic", {"chat_id": chat_id, "message_thread_id": thread_id})
            created += 1
    except TelegramError as exc:
        db.session.rollback()
        current_app.logger.warning("Team topics: %s", exc)
        return created, skipped, str(exc)
    return created, skipped, None


def _post(app, payload):
    with app.app_context():
        try:
            _api("sendMessage", payload)
        except Exception as exc:  # an alert must never break the page that triggered it
            app.logger.warning("Team alert failed: %s", exc)


def alert(key, text):
    """Post a short alert into the team topic `key` (see team_topics.py). Does nothing unless the bot is set up,
    a team group is chosen, its alerts are on and that topic was created. Sent in the background."""
    try:
        if not bot.enabled():
            return False
        g = selected_group()
        if not g or not g.notify:
            return False
        tp = TeamTopic.query.filter_by(chat_id=g.chat_id, key=key).first()
        if not tp:
            return False
        payload = {"chat_id": g.chat_id, "text": text, "disable_web_page_preview": True}
        if tp.thread_id:
            payload["message_thread_id"] = tp.thread_id
    except Exception as exc:
        current_app.logger.warning("Team alert skipped: %s", exc)
        return False
    app = current_app._get_current_object()
    if app.config.get("TEAM_ALERTS_SYNC"):
        _post(app, payload)
    else:
        threading.Thread(target=_post, args=(app, payload), daemon=True).start()
    return True
