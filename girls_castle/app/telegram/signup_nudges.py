"""The first three weeks of a new member on Telegram (marketing plan, 2026-12-29): four messages, 1, 3, 7 and 21 days
after she opened her account, in the evening of her own time zone.

- day 1   the speaking level test (not when she has already taken it).
- day 3   only if she has not been in a voice room yet: come in and just listen.
- day 7   this week's event that is open to her, with its time; without one, the practice rooms.
- day 21  only while she is active and in her free month: what is left for the month to renew, truthfully (a month that
          can no longer renew is not promised), and the next course unless she is already a course student.

Who: members who linked the bot. They share the streak messages' switch (My Castle, /streak_off) and their daily limit
(streak_nudges.py: one a day for a course student, two for others, none after three bot messages that day). A message
that finds no room today goes out on one of the next days (LATE), or not at all.
While these run, the general "we miss you" messages of the first two weeks stay silent (covers), so nobody gets two.
Claimed in TaskNudge (kind "signup") before sending. SIGNUP_NUDGES=0 switches them off.
"""
import html
from datetime import timedelta

from flask import current_app, url_for

from ..courses.tasks import local_day
from ..events.exclusive import can_attend
from ..events.timing import when_text
from ..extensions import db
from ..models import AbsenceNudge, Event, MemberProfile, PlacementAttempt, Role, TaskNudge, User, VoiceSession, MEMBER
from ..models.base import utcnow
from . import absence, bot
from .streak_nudges import DAY_MAX, KINDS, OWN_MAX, OWN_MAX_STUDENT
from .streak_nudges import TEXT as STREAK_TEXT
from .task_nudges import TASK, _claim, offset_of

KIND = "signup"
LATE = {1: 1, 3: 1, 7: 2, 21: 3}     # step -> how many days later it may still go out
HOURS = (17, 21)                     # her local hours
COVER_DAYS = 14
ACTIVE_FOR = timedelta(days=7)

TEXT = {
    "ar": {
        1: "نورتي القلعة يا {name} 🏰\nخطوة واحدة الليلة: اختبار المستوى. احفظي النتيجة، عشان تقارني بيها بعد شهر.",
        3: "يا {name} 🌸\nأول مرة بتخوف، دا عادي. ادخلي الغرفة واسمعي بس، واتكلمي لمن تجهزي.",
        7: "عندك أسبوع في القلعة يا {name} 🎉\nفعالية الأسبوع دا «{title}»\n🗓 {when}\nنحجز ليك مكان؟",
        "7_booked": "عندك أسبوع في القلعة يا {name} 🎉\nمكانك محجوز في «{title}»\n🗓 {when}\nمستنينك 🤍",
        "7_none": "عندك أسبوع في القلعة يا {name} 🎉\nغرف التدرب مفتوحة ليك. عشر دقايق كلام الليلة بتفرق 🤍",
        "21_on": "شهرك قرّب يتم يا {name} 🌸\nباقي ليك {events} عشان يتجدد مجانًا.",
        "21_both": "شهرك قرّب يتم يا {name} 🌸\nباقي ليك {events} ودخول {rooms} للتدرب، عشان يتجدد مجانًا.",
        "21_rooms": "شهرك قرّب يتم يا {name} 🌸\nكملتي الفعاليات 👏 باقي ليك دخول {rooms} للتدرب، وشهرك بيتجدد مجانًا.",
        "21_done": "يا {name}، كملتي التزامك وشهرك الجاي مجانًا 🎉\nفخورين بيك.",
        "21_end": "شهرك قرّب يتم يا {name} 🌸\nالغرف والفعاليات مفتوحة ليك لحدي نهايته، استفيدي منها.",
        "course": "ولو دايرة معلمة تسمعك وخطة كل أسبوع، اكتبي لينا هنا «الكورس الجاي».",
        "btn": {1: "اختبار المستوى 🎤", 3: "ادخلي الغرف 🎧", 7: "احجزي مكانك", 21: "شوفي الفعاليات 🗓"},
        "asked": "تمام، سجلناك للكورس الجاي 🌸\nبنرسل ليك الموعد لمن يتحدد. ما في دفع، وما في التزام.",
    },
    "en": {
        1: "Welcome to the Castle, {name} 🏰\nOne step tonight: the level test. Keep the result, to compare it a month from now.",
        3: "{name} 🌸\nThe first time is scary, and that's normal. Come into a room and just listen, and speak when you're ready.",
        7: "One week in the Castle, {name} 🎉\nThis week's event: “{title}”\n🗓 {when}\nShall we keep you a place?",
        "7_booked": "One week in the Castle, {name} 🎉\nYour place is booked at “{title}”\n🗓 {when}\nSee you there 🤍",
        "7_none": "One week in the Castle, {name} 🎉\nThe practice rooms are open for you. Ten minutes of talking tonight makes a difference 🤍",
        "21_on": "Your month is nearly over, {name} 🌸\n{events} left for it to renew for free.",
        "21_both": "Your month is nearly over, {name} 🌸\n{events} and {rooms} left for it to renew for free.",
        "21_rooms": "Your month is nearly over, {name} 🌸\nYour events are done 👏 {rooms} left and it renews for free.",
        "21_done": "{name}, you kept your commitment and your next month is free 🎉\nWe're proud of you.",
        "21_end": "Your month is nearly over, {name} 🌸\nThe rooms and events are open to you until it ends, so make the most of them.",
        "course": "And if you'd like a teacher who listens to you and a weekly plan, write “next course” to us here.",
        "btn": {1: "Level test 🎤", 3: "Open the rooms 🎧", 7: "Book my place", 21: "See the events 🗓"},
        "asked": "You're on the list for the next course 🌸\nWe'll send you the date once it is set. No payment and no commitment.",
    },
}


def wants(profile):
    """Can these messages reach her?"""
    return bool(current_app.config.get("SIGNUP_NUDGES", True) and bot.enabled() and profile and profile.telegram_chat_id
                and profile.telegram_reminders and profile.streak_reminders)


def covers(user, today):
    """The first two weeks belong to these messages: the general absence ladder does not write to her as well."""
    return wants(user.profile) and (today - local_day(user.created_at)).days < COVER_DAYS


def due_step(days):
    return next((step for step, late in LATE.items() if step <= days <= step + late), None)


def next_event(user, now):
    """The first event of the coming week she can attend and still find a place in (or has already booked)."""
    rows = (Event.query.filter(Event.is_published.is_(True), Event.tower_card_id.is_(None), Event.batch_id.is_(None),
                               Event.starts_at > now + timedelta(hours=2), Event.starts_at <= now + timedelta(days=7))
            .order_by(Event.starts_at).all())
    for ev in rows:
        booked = any(r.user_id == user.id for r in ev.rsvps)
        if can_attend(ev, user) and (booked or ev.seats_left()):
            return ev, booked
    return None, False


def _message(user, step, now, student):
    """(text, button path) or None when this step has nothing for her."""
    lang = absence.lang_of(user)
    tx = TEXT[lang]
    name = html.escape(user.first_name or "")
    rooms = url_for("practice.index")
    if step == 1:
        if PlacementAttempt.query.filter_by(user_id=user.id).first():
            return None
        return tx[1].format(name=name), url_for("placement.test"), tx["btn"][1]
    if step == 3:
        if VoiceSession.query.filter_by(user_id=user.id).first():
            return None
        return tx[3].format(name=name), rooms, tx["btn"][3]
    if step == 7:
        ev, booked = next_event(user, now)
        if ev is None:
            return tx["7_none"].format(name=name), rooms, tx["btn"][3]
        text = tx["7_booked" if booked else 7].format(name=name, title=html.escape(ev.title),
                                                       when=when_text(ev.starts_at, lang, user.profile.tz_offset))
        return text, url_for("events.detail", event_id=ev.id), tx["btn"][21 if booked else 7]
    from ..free_month import progress, rule_words
    p = progress(user, now)
    if p is None or p["end"] <= now or not user.last_seen_at or user.last_seen_at < now - ACTIVE_FOR:
        return None
    left = p["need_events"] - p["events"]
    rooms_left = p["need_rooms"] - p["rooms"]
    words = rule_words({"events": left, "rooms": rooms_left}, lang)
    key = ("21_done" if p["state"] == "ahead" or (p["state"] == "done" and p["renew"])
           else "21_end" if p["state"] != "on" or not p["renew"]
           else "21_rooms" if left <= 0 else "21_both" if rooms_left > 0 else "21_on")
    text = tx[key].format(name=name, **words)
    if not student:
        text += "\n\n" + tx["course"]
    return text, url_for("events.index"), tx["btn"][21]


def run_signup_nudges(now=None):
    """One round of the background loop. Returns how many were sent."""
    if not (current_app.config.get("SIGNUP_NUDGES", True) and bot.enabled()):
        return 0
    now = now or utcnow()
    oldest = now - timedelta(days=max(s + late for s, late in LATE.items()) + 2)
    members = (User.query.join(MemberProfile, MemberProfile.user_id == User.id).join(Role, Role.id == User.role_id)
               .filter(Role.name == MEMBER, User.is_active_account.is_(True), User.created_at > oldest,
                       MemberProfile.telegram_chat_id.isnot(None), MemberProfile.telegram_reminders.is_(True),
                       MemberProfile.streak_reminders.is_(True)).all())
    course, total = None, 0
    for user in members:
        here = timedelta(minutes=offset_of(user.profile))
        day = (now + here).date()
        step = due_step((day - (user.created_at + here).date()).days)
        if step is None or not HOURS[0] <= (now + here).hour < HOURS[1]:
            continue
        rows = TaskNudge.query.filter(TaskNudge.user_id == user.id, TaskNudge.kind != TASK).all()
        if any(r.kind == KIND and r.key == str(step) for r in rows):
            continue
        if course is None:
            course = {u.id for u in absence.students(local_day(now))}
        today = [r for r in rows if r.day == day]
        away = [a for a in AbsenceNudge.query.filter(AbsenceNudge.user_id == user.id, AbsenceNudge.telegram_ok.is_(True),
                                                     AbsenceNudge.sent_at > now - timedelta(days=1))
                if (a.sent_at + here).date() == day]
        student = user.id in course
        if (away or len(today) >= DAY_MAX
                or sum(r.kind in KINDS for r in today) >= (OWN_MAX_STUDENT if student else OWN_MAX)):
            continue
        message = _message(user, step, now, student)
        if message is None:
            continue
        text, path, label = message
        if not any(r.kind in KINDS for r in rows):
            text += "\n\n" + STREAK_TEXT[absence.lang_of(user)]["hint"]
        row = _claim(user.id, day, KIND, str(step), now)
        if row is None:
            continue
        result = bot.deliver(user.profile.telegram_chat_id, text, (label, bot.site_url() + path))
        if result == bot.UNREACHED:        # Telegram is down for now: the next round tries again
            db.session.delete(row)
        else:
            row.telegram_ok = result == bot.SENT
            total += 1
        db.session.commit()
    return total
