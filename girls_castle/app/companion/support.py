"""Questions Dalila could not answer go to the team, and the team's answer comes back to the member.

1. She presses «أرسلي سؤالي للفريق» under an answer (or under Dalila's message on Telegram). Nothing is sent without
   her press, except on Telegram when Dalila does not know: there every message has always gone to the team.
2. The team sees it in Admin > Members > Members' questions, in the site notifications of the admins, and in the
   «moderation» topic of the team's Telegram group.
3. The answer reaches her as a site notification and, when she linked the bot, as a Telegram message. Her questions
   and the answers stay on her /companion/ page.
4. If the answer suits everyone, the admin ticks «teach Dalila»: from then on Dalila gives it herself (articles.taught()).
"""
from datetime import timedelta
from html import escape

from flask import url_for

from ..extensions import db
from ..i18n import translate as t
from ..models import ADMIN, SUPER_ADMIN, Role, SupportQuestion, User
from ..models.base import utcnow
from ..services import notify

PER_DAY = 5
BODY_MAX = 1000


def send(user, body, page="", source="site"):
    """(question, problem): problem is None, "empty" or "limit". The same question sent twice is kept once. Commits."""
    from ..telegram import team
    body = (body or "").strip()[:BODY_MAX]
    if len(body) < 3:
        return None, "empty"
    same = SupportQuestion.query.filter_by(user_id=user.id, body=body, status="open").first()
    if same:
        return same, None
    if SupportQuestion.query.filter(SupportQuestion.user_id == user.id,
                                    SupportQuestion.created_at > utcnow() - timedelta(days=1)).count() >= PER_DAY:
        return None, "limit"
    q = SupportQuestion(user_id=user.id, body=body, page=(page or "")[:120] or None, source=source)
    db.session.add(q)
    db.session.flush()
    where = url_for("admin.support") + f"#q{q.id}"
    name = user.full_name.replace("|", " ").replace("=", " ")       # notification params are stored as "k=v|k=v"
    for staff in User.query.join(Role).filter(Role.name.in_((SUPER_ADMIN, ADMIN)), User.is_active_account.is_(True)):
        notify(staff.id, "notif.support_new", where, name=name[:80])
    db.session.commit()
    team.alert("moderation", f"❓ سؤال من {user.full_name} لم تعرف دليلة جوابه:\n«{body[:600]}»\n\n"
                             f"الرد من الإدارة: {url_for('admin.support', _external=True)}#q{q.id}")
    return q, None


def reply(question, text, by, general=None):
    """Save the team's answer and tell her. `general` = the question in general words, when Dalila should learn it."""
    from ..telegram import absence, bot
    first = question.answer != text
    question.answer, question.status = text, "answered"
    question.answered_by_id, question.answered_at = by.id, utcnow()
    question.taught, question.general = bool(general), (general or None)
    if first:
        notify(question.user_id, "notif.support_answer", url_for("companion.page") + "#my-questions")
    db.session.commit()
    pr = question.user.profile
    if first and bot.enabled() and pr and pr.telegram_chat_id:
        lang = absence.lang_of(question.user)
        bot.send(pr.telegram_chat_id, t("support.tg_answer", lang).format(question=escape(question.body[:300]), answer=escape(text[:2500])))
    return first
