"""Absence follow-up for course students.

A student counts as away when she has not opened the platform, attended a session or worked on a lesson.
After 2, 3, 7 and 14 days away the bot sends her one warm private message on Telegram (only if she linked
the bot), never scolding, and the course team gets one short daily digest in the «courses» topic of the team
group. A reply from her to the bot stops the ladder and goes to the team; when she comes back she gets a
small welcome. Staff see everyone on Admin -> Follow-up.
"""
import html
from datetime import date, timedelta

from flask import current_app, url_for
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError

from ..extensions import db
from ..models import AbsenceNudge, Attendance, Batch, Enrollment, LessonProgress, Role, Session, User, MEMBER
from ..models.base import utcnow
from . import bot

STEPS = (2, 3, 7, 14)       # absence days that get a message
STOP_AFTER = 21             # no messages after three weeks away: the door stays open, we stop knocking
REPLIED, WELCOME = 0, -1    # special `step` values in AbsenceNudge
TZ = timedelta(hours=3)     # Asia/Riyadh (Sudan is one hour behind: still a good evening hour)
SEND_HOURS = (17, 22)       # local hours when ladder messages go out (17:00 to 21:59)
SEEN_EVERY = timedelta(minutes=30)
ACTIVE_ATTENDANCE = ("present", "late", "excused")   # an excused absence is contact, not a disappearance

# {name} is her first name. Sudanese-friendly, warm, short, always one easy way back.
TEXT = {
    "ar": {
        2: "يا {name} 🤍\nافتقدناكي اليومين ديل في القلعة.\nكل شي تمام معاكي؟\n\n"
           "لو اليوم مزحوم، 10 دقايق بس بتفرق: درس قصير أو جملة وحدة مع المدربة الآلية، وبتتحسب ليكي ✓",
        3: "اشتقنا لصوتك يا {name} 🌸\nمكانك في الدفعة محفوظ، والبنات بيسألن عليكي.\n\n"
           "ابدئي بخطوة صغيرة الليلة: افتحي درس اليوم أو ادخلي غرفة التدريب 10 دقايق بس.\n"
           "نحنا متابعينك ومعاكي خطوة بخطوة 🤍",
        7: "يا {name}، أسبوع كامل والقلعة ناقصاها صوتك 🏰\nالغياب بيحصل لأي زول، والمهم إنك ترجعي، وما في أي لوم.\n\n"
           "لو في حاجة مصعّبة عليكي (الوقت، النت، المستوى، أو ظرف خاص) ردّي على الرسالة دي ولو بكلمة وحدة، "
           "والمشرفة بتتواصل معاكي ونرتب ليكي خطة أخف تناسبك 🤍",
        14: "يا {name} 🌷\nحبينا نطمّن عليكي، وكل الفريق بيتمنى ليكي الخير.\n"
            "الباب مفتوح ليكي دايمًا، وما في أي ضغط.\n\n"
            "لو حابة نغيّر ليكي الوقت أو المجموعة، أو نحفظ ليكي مقعد في الدفعة الجاية، ردّي هنا بس ونحنا بنرتب كل شي.\n"
            "مستنينك 🤍",
        WELCOME: "يا {name} رجعتي! 🎉\nفرحنا شديد برجعتك للقلعة.\nكملي من وين ما وقفتي، وكل خطوة صغيرة بتفرق 🌸",
        "btn": "ادخلي القلعة 🏰",
        "reply": "وصلت رسالتك لفريق الدورة 🤍\nالمشرفة بتتواصل معاكي قريب.",
    },
    "en": {
        2: "Hi {name} 🤍\nWe missed you these two days at the Castle.\nIs everything OK?\n\n"
           "If today is busy, just 10 minutes makes a difference: a short lesson or one sentence with the speaking "
           "coach, and it counts ✓",
        3: "We miss your voice, {name} 🌸\nYour seat in the batch is kept and the girls are asking about you.\n\n"
           "Start small tonight: open today's lesson or join a practice room for just 10 minutes.\n"
           "We're following along with you, step by step 🤍",
        7: "{name}, a whole week and the Castle misses your voice 🏰\nBreaks happen to everyone; what matters is "
           "coming back, and there's no blame at all.\n\nIf something is making it hard (time, internet, level or "
           "something personal), reply to this message, even with one word, and your supervisor will reach out "
           "and make you a lighter plan 🤍",
        14: "{name} 🌷\nWe wanted to check on you, and the whole team wishes you well.\nThe door is always open, "
            "with no pressure.\n\nIf you'd like a different time or group, or a seat kept for you in the next batch, "
            "just reply here and we'll arrange everything.\nWe're waiting for you 🤍",
        WELCOME: "{name}, you're back! 🎉\nWe're so happy to see you at the Castle again.\nPick up where you left "
                 "off; every small step counts 🌸",
        "btn": "Open the Castle 🏰",
        "reply": "Your message reached the course team 🤍\nYour supervisor will contact you soon.",
    },
}


def local_now(now=None):
    return (now or utcnow()) + TZ


def local_day(dt):
    return (dt + TZ).date() if dt else None


def lang_of(user):
    return "ar" if (user.preferred_language or "ar") == "ar" else "en"


def touch(user):
    """Remember that she opened the platform. Writes at most every 30 minutes per member."""
    now = utcnow()
    if user.last_seen_at is None or user.last_seen_at < now - SEEN_EVERY:
        user.last_seen_at = now
        try:
            db.session.commit()
        except Exception:
            db.session.rollback()


def _running(today):
    return (Batch.query.filter(Batch.status.in_(("open", "running")), Batch.start_date <= today,
                               Batch.end_date >= today))


def students(today, batches=None):
    """{user: [batches]} for members with an active seat in a batch that is running today."""
    ids = [b.id for b in (batches if batches is not None else _running(today).all())
           if b.status in ("open", "running") and b.start_date <= today <= b.end_date]
    if not ids:
        return {}
    rows = (db.session.query(User, Batch).join(Enrollment, Enrollment.user_id == User.id)
            .join(Batch, Batch.id == Enrollment.batch_id).join(Role, Role.id == User.role_id)
            .filter(Enrollment.batch_id.in_(ids), Enrollment.status == "active", Role.name == MEMBER,
                    User.is_active_account.is_(True)).all())
    out = {}
    for u, b in rows:
        out.setdefault(u, []).append(b)
    return out


def last_activity(user):
    """Latest moment she showed up: opened the platform, attended a session (or excused) or touched a lesson."""
    att = (db.session.query(func.max(Session.starts_at)).join(Attendance, Attendance.session_id == Session.id)
           .filter(Attendance.user_id == user.id, Attendance.status.in_(ACTIVE_ATTENDANCE),
                   Session.starts_at <= utcnow()).scalar())
    lesson = db.session.query(func.max(LessonProgress.updated_at)).filter(LessonProgress.user_id == user.id).scalar()
    times = [t for t in (user.last_seen_at, user.last_login_at, att, lesson, user.created_at) if t]
    return max(times) if times else None


def anchor_for(user, batches):
    """The day her current absence is counted from: her last activity, but never before her batch started."""
    last = local_day(last_activity(user))
    start = min(b.start_date for b in batches) if batches else None
    days = [d for d in (last, start) if d]
    return max(days) if days else None


def due_step(days):
    if days is None or days < STEPS[0] or days >= STOP_AFTER:
        return None
    return max(s for s in STEPS if s <= days)


def level(days):
    """Colour for the follow-up page: green, yellow (2-3 days), orange (4-6), red (a week or more)."""
    if days is None or days < 2:
        return "ok"
    if days < 4:
        return "watch"
    if days < 7:
        return "worry"
    return "alert"


def _link():
    return bot.site_url() + url_for("member.dashboard")


def _send(user, key):
    pr = user.profile
    if not (bot.enabled() and pr and pr.telegram_chat_id and pr.telegram_reminders):
        return False
    lang = lang_of(user)
    text = TEXT[lang][key].format(name=html.escape(user.first_name or user.full_name or ""))
    return bot.send(pr.telegram_chat_id, text, (TEXT[lang]["btn"], _link()))


def _claim(user_id, anchor, step):
    row = AbsenceNudge(user_id=user_id, anchor=anchor, step=step)
    db.session.add(row)
    try:
        db.session.commit()   # claim first: the unique key stops a second worker sending it again
    except IntegrityError:
        db.session.rollback()
        return None
    return row


def in_send_window(now=None):
    hour = local_now(now).hour
    lo, hi = current_app.config.get("ABSENCE_SEND_HOURS") or SEND_HOURS
    return lo <= hour < hi


def run_absence_nudges(now=None, force=False):
    """Send today's ladder messages (once per student per step) and post the team digest.
    Runs from the background loop in the evening window; `force` ignores the window (CLI / tests)."""
    if not current_app.config.get("ABSENCE_NUDGES", True):
        return 0
    now = now or utcnow()
    if not force and not in_send_window(now):
        return 0
    today = local_now(now).date()
    digest = []
    for user, batches in students(today).items():
        anchor = anchor_for(user, batches)
        days = (today - anchor).days if anchor else None
        step = due_step(days)
        if not step:
            continue
        done = {r.step for r in AbsenceNudge.query.filter_by(user_id=user.id, anchor=anchor)}
        if REPLIED in done or any(s >= step for s in done if s > 0):
            continue
        row = _claim(user.id, anchor, step)
        if not row:
            continue
        row.telegram_ok = _send(user, step)
        db.session.commit()
        digest.append((step, days, user, row.telegram_ok))
    if digest:
        _post_digest(digest)
    return len(digest)


def _post_digest(digest):
    from . import team
    lines = ["📋 متابعة الغياب اليوم"]
    names = {2: "يومين", 3: "3 أيام", 7: "أسبوع", 14: "أسبوعين"}
    for step in STEPS:
        group = [d for d in digest if d[0] == step]
        if not group:
            continue
        lines.append(f"\n• غياب {names[step]}:")
        for _, days, u, ok in group:
            handle = f" @{u.profile.telegram_username}" if u.profile and u.profile.telegram_username else ""
            mark = "✅ وصلتها رسالة البوت" if ok else "✋ البوت ما وصلها، تواصلي معها بالخاص"
            lines.append(f"  - {u.full_name}{handle} ({days} يوم): {mark}")
    lines.append("\nالقائمة كاملة: لوحة الإدارة ← متابعة الغياب")
    team.alert("courses", "\n".join(lines))


def welcome_back(now=None):
    """She came back after we messaged her: one small celebration, once per absence."""
    if not current_app.config.get("ABSENCE_NUDGES", True):
        return 0
    now = now or utcnow()
    since = now - timedelta(days=30)
    rows = (AbsenceNudge.query.filter(AbsenceNudge.step > 0, AbsenceNudge.telegram_ok.is_(True),
                                      AbsenceNudge.sent_at >= since).all())
    latest = {}
    for r in rows:
        if r.user_id not in latest or r.anchor > latest[r.user_id].anchor:
            latest[r.user_id] = r
    sent = 0
    for r in latest.values():
        user = r.user
        last = local_day(last_activity(user))
        if not last or last <= r.anchor:
            continue
        if AbsenceNudge.query.filter_by(user_id=user.id, anchor=r.anchor, step=WELCOME).first():
            continue
        row = _claim(user.id, r.anchor, WELCOME)
        if not row:
            continue
        row.telegram_ok = _send(user, WELCOME)
        db.session.commit()
        sent += 1
    return sent


def note_reply(profile, text):
    """She wrote to the bot: stop the ladder for this absence and pass her words to the course team."""
    from . import team
    user = profile.user
    today = local_now().date()
    batches = students(today).get(user, [])
    anchor = anchor_for(user, batches) if batches else today
    if anchor and not AbsenceNudge.query.filter_by(user_id=user.id, anchor=anchor, step=REPLIED).first():
        _claim(user.id, anchor, REPLIED)
    handle = f" @{profile.telegram_username}" if profile.telegram_username else ""
    team.alert("courses", f"💬 رد من {user.full_name}{handle} على بوت القلعة:\n«{text[:800]}»\n\nتواصلي معها بالخاص 🤍")
    return TEXT[lang_of(user)]["reply"]


def follow_up_rows(batches, today=None):
    """Rows for Admin -> Follow-up, most absent first."""
    today = today or local_now().date()
    rows = []
    for user, bs in students(today, batches).items():
        anchor = anchor_for(user, bs)
        days = (today - anchor).days if anchor else None
        last = (AbsenceNudge.query.filter(AbsenceNudge.user_id == user.id, AbsenceNudge.step != WELCOME)
                .order_by(AbsenceNudge.sent_at.desc()).first())
        rows.append({"user": user, "batches": bs, "days": days, "level": level(days), "last": last,
                     "linked": bool(user.profile and user.profile.telegram_chat_id),
                     "handle": user.profile.telegram_username if user.profile else None})
    rows.sort(key=lambda r: (-(r["days"] or 0), r["user"].full_name))
    return rows
