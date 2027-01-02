"""Dalila inside the castle's Telegram bot: a linked member asks a question there and gets the same answer as on the site.

- Only messages that look like a question. Anything else ("the net is down here", "thank you") still goes to the course
  team as before (absence.note_reply), and so does everything a member writes in the days after an absence message:
  she is answering a person then.
- Somebody asking when a course starts or what it costs is passed to the team too: that is a person to win, not a how-to.
- When Dalila does not know, the question goes to the team at once and the answer comes back here. When she does, a
  button under her answer still sends it to them.
- The AI can take some seconds, so the answer is sent from a background thread: Telegram must not wait for the webhook.
"""
import re
import threading
from datetime import timedelta
from html import escape

from flask import current_app
from limits import parse

from ..companion import brain, support
from ..extensions import db, limiter
from ..i18n import translate as t
from ..models import AbsenceNudge, MemberProfile
from ..models.base import utcnow
from . import absence, bot

ABSENCE_DAYS = 3
LIMIT = parse("40 per day")
_ASKS = re.compile(r"[؟?]|^\W*(?:كيف|وين|أين|اين|متى|متين|هل|كم|ليش|ليه|لماذا|ماذا|شنو|ما هي|ما هو|من وين|ممكن|عندي مشكلة|"
                   r"how|where|when|what|why|which|can i|can you|do i|is there|help)\b", re.I)


# wanting to join a course is for the teacher, not for a robot: those messages stay with the team
_WANTS_COURSE = re.compile(r"(?=.*(?:كورس|دورة|دورات|course))(?=.*(?:متى|متين|كم|سعر|أسجل|اسجل|التسجيل|when|price|cost|join|enrol))", re.I | re.S)


def asks(profile, text):
    """Is this message a question for Dalila?"""
    if not _ASKS.search(text) or _WANTS_COURSE.search(text):
        return False
    last = (AbsenceNudge.query.filter(AbsenceNudge.user_id == profile.user_id, AbsenceNudge.step > 0,
                                      AbsenceNudge.sent_at > utcnow() - timedelta(days=ABSENCE_DAYS)).first())
    return last is None


def reply(profile, text, message_id=None):
    app = current_app._get_current_object()
    if app.config.get("TEAM_ALERTS_SYNC"):
        _reply(profile, text, message_id)
    else:
        threading.Thread(target=_in_background, args=(app, bot.site_url() or "http://localhost", profile.id, text, message_id), daemon=True).start()


def _in_background(app, base, profile_id, text, message_id):
    with app.test_request_context(base_url=base):      # url_for and the settings need a request
        try:
            profile = db.session.get(MemberProfile, profile_id)
            if profile and profile.telegram_chat_id:
                _reply(profile, text, message_id)
        except Exception as exc:  # noqa: BLE001
            app.logger.warning("Dalila on Telegram: %s", exc)
        finally:
            db.session.remove()


def _reply(profile, text, message_id):
    user, chat = profile.user, profile.telegram_chat_id
    lang = brain.lang_of(text, absence.lang_of(user))
    if limiter.enabled and not limiter.limiter.hit(LIMIT, "dalila-telegram", str(user.id)):
        return pass_on(profile, text, lang)
    got = brain.answer(text[:800], lang, user, page="the Telegram bot")
    if not got["solved"]:
        return pass_on(profile, text, lang)
    rows = [[(link["label"], bot.site_url() + link["url"])] for link in brain.links(got["pages"], lang, user)
            if bot.site_url().startswith("https://")]
    rows.append([(t("support.tg_button", lang), "sup:team")])
    bot.send(chat, escape(got["reply"]), rows=rows, reply_to=message_id)


def pass_on(profile, text, lang=None):
    """Send her question to the team and tell her."""
    lang = lang or brain.lang_of(text, absence.lang_of(profile.user))
    _question, problem = support.send(profile.user, text, source="telegram")
    bot.send(profile.telegram_chat_id, t(f"support.{problem}" if problem else "support.tg_sent", lang, n=support.PER_DAY))
