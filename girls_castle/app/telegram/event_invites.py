"""The Telegram message for an invitation to an event (app/events/invites.py), with a button that books at once.

One message per event, naming everyone who invited her since the last one; at most DAY_MAX in 24 hours, in her waking
hours, and only to members who linked the bot and want messages from friends (/streak_off stops them). An invitation
that can't go out waits, and is dropped once she answered, the event ended or filled up, or she may no longer book it; the
notification in the castle is there in any case. Claimed before sending, so several workers never send one twice.
"""
import html
from datetime import timedelta

from flask import url_for

from ..events.exclusive import can_attend
from ..events.invites import book, decline
from ..events.timing import saved_offset, when_text
from ..extensions import db
from ..models import Event, EventInvite
from ..models.base import utcnow
from . import absence, bot
from .task_nudges import WAKING, offset_of

DAY_MAX = 3

TEXT = {
    "ar": {"one": "🌸 {names} تدعوكِ لحضور فعالية معها", "many": "🌸 {names} يدعونكِ لحضور فعالية معهن",
           "body": "«{title}»\n🗓 {when}", "yes": "سأحضر ✅", "no": "ليس هذه المرة", "open": "تفاصيل الفعالية",
           "ok": "تم حجز مقعدكِ في «{title}» 🎉\n🗓 {when}\nسنذكّركِ قبل الموعد.",
           "already": "مقعدكِ محجوز في «{title}» 🌸\n🗓 {when}", "full": "اكتملت مقاعد «{title}» قبل قليل. نلقاكِ في فعالية أخرى 🌸",
           "ended": "انتهت هذه الفعالية. نلقاكِ في فعالية أخرى 🌸", "locked": "الحجز غير متاح من هنا. افتحي صفحة الفعالية لمعرفة التفاصيل.",
           "declined": "لا بأس، نلقاكِ في مرة قادمة 🤍", "gone": "هذه الدعوة لم تعد متاحة.",
           "hint": "لإيقاف رسائل الحماس والصديقات: /streak_off", "and": " و"},
    "en": {"one": "🌸 {names} invites you to an event with her", "many": "🌸 {names} invite you to an event with them",
           "body": "“{title}”\n🗓 {when}", "yes": "I'll be there ✅", "no": "Not this time", "open": "Event details",
           "ok": "Your seat in “{title}” is booked 🎉\n🗓 {when}\nWe'll remind you before it starts.",
           "already": "You already have a seat in “{title}” 🌸\n🗓 {when}", "full": "“{title}” has just filled up. See you at another event 🌸",
           "ended": "This event is over. See you at another one 🌸", "locked": "You can't book from here. Open the event page for details.",
           "declined": "No problem, see you next time 🤍", "gone": "This invitation is no longer available.",
           "hint": "To stop streak and friend messages: /streak_off", "and": " and "},
}


def _event_ok(ev, user, now):
    return ev.is_published and ev.ends_at > now and can_attend(ev, user) and ev.seats_left() > 0


def run_event_invites(now=None):
    """Send what waits. Returns how many messages went out."""
    now = now or utcnow()
    if not bot.enabled():
        return 0
    groups = {}
    for i in EventInvite.query.filter(EventInvite.told_at.is_(None), EventInvite.status == "pending").order_by(EventInvite.id):
        groups.setdefault((i.invitee_id, i.event_id), []).append(i)
    total = 0
    for rows in list(groups.values()):
        user, ev, ids = rows[0].invitee, rows[0].event, [i.id for i in rows]
        pr = user.profile
        if not (pr and pr.telegram_chat_id and pr.telegram_reminders and pr.streak_reminders and user.is_active) \
                or not _event_ok(ev, user, now):
            _mark(ids, now, "skipped")
            db.session.commit()
            continue
        if not WAKING[0] <= (now + timedelta(minutes=offset_of(pr))).hour < WAKING[1]:
            continue
        sent = {(e, at) for e, at in db.session.query(EventInvite.event_id, EventInvite.told_at).filter(
            EventInvite.invitee_id == user.id, EventInvite.told_at > now - timedelta(days=1), EventInvite.told == "sent")}
        if len(sent) >= DAY_MAX:
            continue
        lang = absence.lang_of(user)
        tx, names = TEXT[lang], [html.escape(i.inviter.first_name) for i in rows]
        text = (tx["one" if len(names) == 1 else "many"].format(names=tx["and"].join(names)) + "\n\n"
                + tx["body"].format(title=html.escape(ev.title), when=when_text(ev.starts_at, lang, saved_offset(user)))
                + "\n\n" + tx["hint"])
        buttons = [[(tx["yes"], f"evi:yes:{ev.id}"), (tx["no"], f"evi:no:{ev.id}")],
                   [(tx["open"], bot.site_url() + url_for("events.detail", event_id=ev.id))]]
        chat_id = pr.telegram_chat_id
        if _mark(ids, now, "sent") != len(ids):       # another worker has it
            db.session.rollback()
            continue
        db.session.commit()
        result = bot.deliver(chat_id, text, rows=buttons)
        if result == bot.UNREACHED:                   # Telegram is down for now: the next round tries again
            EventInvite.query.filter(EventInvite.id.in_(ids)).update({"told_at": None, "told": None}, synchronize_session=False)
        elif result == bot.REFUSED:
            EventInvite.query.filter(EventInvite.id.in_(ids)).update({"told": "refused"}, synchronize_session=False)
        else:
            total += 1
        db.session.commit()
    return total


def _mark(ids, now, told):
    return EventInvite.query.filter(EventInvite.id.in_(ids), EventInvite.told_at.is_(None)).update(
        {"told_at": now, "told": told}, synchronize_session=False)


def answer(profile, data):
    """She pressed a button under the message ("yes:12" / "no:12"): do it, and return what the bot says."""
    user = profile.user
    lang = absence.lang_of(user)
    tx = TEXT[lang]
    word, _, event_id = data.partition(":")
    ev = db.session.get(Event, int(event_id)) if event_id.isdigit() and len(event_id) < 10 else None
    if (ev is None or not ev.is_published or not user.is_active or word not in ("yes", "no")
            or not EventInvite.query.filter_by(event_id=ev.id, invitee_id=user.id).first()):
        return tx["gone"]
    if word == "no":
        said = "already" if any(r.user_id == user.id for r in ev.rsvps) else "declined"
        if said == "declined":
            decline(ev, user)
    else:
        said = book(ev, user) if can_attend(ev, user) else "locked"
    db.session.commit()
    return tx[said].format(title=html.escape(ev.title), when=when_text(ev.starts_at, lang, saved_offset(user)))
