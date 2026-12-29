"""Absence follow-up for every member.

A member counts as away when she has not opened the platform, attended a session or worked on a lesson.

- Course students (an active seat in a running batch): after 2, 3, 7 and 14 days away.
- Every other member (Way to Speak, community...): a lighter ladder after 3, 7 and 14 days.

Each step sends one warm message, never scolding, by Telegram (only if she linked the bot: Telegram does not let
a bot write first to a username) and by email (if SMTP is configured and she did not stop the emails). The email
carries the link to connect the bot, so more members become reachable on Telegram. The course team gets one
short daily digest in the «courses» topic of the team group, with the handles of those the bot cannot reach. A
reply from her to the bot stops the ladder and goes to the team; when she comes back she gets a small welcome.
Staff see course students on Admin -> Follow-up.
"""
import html
from datetime import date, timedelta

from flask import current_app, url_for
from itsdangerous import BadSignature, URLSafeSerializer
from sqlalchemy import func, or_
from sqlalchemy.exc import IntegrityError

from ..extensions import db
from ..models import AbsenceNudge, Attendance, Batch, Enrollment, LessonProgress, Role, Session, User, MEMBER
from ..models.base import utcnow
from . import bot

STEPS = (2, 3, 7, 14)       # absence days that get a message (course students)
GENERAL_STEPS = (3, 7, 14)  # members without a running course seat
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

# Members without a running course seat (Tower 2, community...): lighter ladder, nothing about a batch.
GENERAL_TEXT = {
    "ar": {
        3: "يا {name} 🌸\nاشتقنا ليكي في القلعة!\nفي تحديات جديدة هذا الأسبوع وغرف تدريب مفتوحة، "
           "و10 دقايق بس بتفرق في طريقك للإنجليزي 🤍",
        7: "يا {name}، أسبوع والقلعة ناقصاها صوتك 🏰\nما في أي لوم، المهم ترجعي بخطوة صغيرة: تحدي الأسبوع "
           "أو جملة وحدة مع المدربة الآلية.\n\nلو في شي مصعّب عليكي (الوقت، النت، المستوى) ردّي علينا ولو بكلمة، "
           "ونحنا بنساعدك 🤍",
        14: "يا {name} 🌷\nحبينا نطمّن عليكي. الباب مفتوح ليكي دايمًا وبدون أي ضغط.\n"
            "لما تكوني جاهزة، مكانك محفوظ والبنات مستنينك 🤍",
    },
    "en": {
        3: "Hi {name} 🌸\nWe miss you at the Castle!\nThere are new challenges this week and open practice rooms; "
           "just 10 minutes makes a difference on your way to English 🤍",
        7: "{name}, a week without your voice at the Castle 🏰\nNo blame at all; just come back with one small step: "
           "this week's challenge or one sentence with the speaking coach.\n\nIf something is making it hard "
           "(time, internet, level), reply to us, even with one word, and we'll help 🤍",
        14: "{name} 🌷\nWe wanted to check on you. The door is always open, with no pressure.\n"
            "Whenever you're ready, your place is kept and the girls are waiting for you 🤍",
    },
}

EMAIL = {
    "ar": {
        "subject": "اشتقنا ليكي في القلعة 🤍",
        "subject_welcome": "فرحنا برجعتك للقلعة 🎉",
        "open": "ادخلي القلعة من هنا:",
        "tg": "عشان توصلك رسائلنا على تلغرام، اربطي حسابك مرة واحدة من هنا:",
        "stop": "ما عايزة رسائل الإيميل دي؟ أوقفيها من هنا:",
        "sign": "فريق القلعة 🏰",
    },
    "en": {
        "subject": "We miss you at the Castle 🤍",
        "subject_welcome": "So happy you're back at the Castle 🎉",
        "open": "Open the Castle here:",
        "tg": "To get our messages on Telegram, link your account once here:",
        "stop": "Don't want these emails? Stop them here:",
        "sign": "The Castle team 🏰",
    },
}



def local_now(now=None):
    return (now or utcnow()) + TZ


def local_day(dt):
    return (dt + TZ).date() if dt else None


def lang_of(user):
    return "ar" if (user.preferred_language or "ar") == "ar" else "en"


def touch(user, tz_offset=None):
    """Remember that she opened the platform, and her time zone. Writes at most every 30 minutes per member."""
    now = utcnow()
    if user.last_seen_at is None or user.last_seen_at < now - SEEN_EVERY:
        user.last_seen_at = now
        if tz_offset is not None and user.profile is not None:
            user.profile.tz_offset = tz_offset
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


def due_step(days, steps=STEPS):
    if days is None or days < steps[0] or days >= STOP_AFTER:
        return None
    return max(s for s in steps if s <= days)


def away_members(today, skip_ids=()):
    """Members (not course students) who have not opened the platform for GENERAL_STEPS[0] days or more:
    {user: None}. Pre-filtered in SQL on last_seen_at so the evening run stays light."""
    cutoff = utcnow() - timedelta(days=GENERAL_STEPS[0] - 1)
    q = (User.query.join(Role, Role.id == User.role_id)
         .filter(Role.name == MEMBER, User.is_active_account.is_(True),
                 or_(User.last_seen_at.is_(None), User.last_seen_at < cutoff)))
    if skip_ids:
        q = q.filter(User.id.notin_(list(skip_ids)))
    return {u: None for u in q.all()}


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


def _text(user, key, general=False):
    lang = lang_of(user)
    table = GENERAL_TEXT if general and key in GENERAL_TEXT[lang] else TEXT
    return table[lang][key]


def _send(user, key, general=False):
    """bot.SENT, bot.REFUSED, bot.UNREACHED, or None when the bot has no way to write to her."""
    pr = user.profile
    if not (bot.enabled() and pr and pr.telegram_chat_id and pr.telegram_reminders):
        return None
    lang = lang_of(user)
    text = _text(user, key, general).format(name=html.escape(user.first_name or user.full_name or ""))
    return bot.deliver(pr.telegram_chat_id, text, (TEXT[lang]["btn"], _link()))


def _serializer():
    return URLSafeSerializer(current_app.config["SECRET_KEY"], salt="absence-email-stop")


def stop_token(user):
    return _serializer().dumps(user.id)


def user_from_token(token):
    try:
        uid = _serializer().loads(token)
    except BadSignature:
        return None
    return db.session.get(User, uid) if isinstance(uid, int) else None


def _email(user, key, general=False):
    """The same warm message by email, with the way in, the Telegram link (if not linked yet) and a stop link."""
    from ..services import mail_enabled, send_mail
    pr = user.profile
    if not (mail_enabled() and user.email and pr and pr.email_reminders):
        return False
    lang = lang_of(user)
    e = EMAIL[lang]
    site = bot.site_url()
    stop = site + url_for("telegram.email_stop", token=stop_token(user))
    parts = [_text(user, key, general).format(name=user.first_name or user.full_name or ""), "",
             f"{e['open']}\n{_link()}"]
    if bot.enabled() and not pr.telegram_chat_id:
        parts += ["", f"{e['tg']}\n{site + url_for('telegram.link')}"]
    parts += ["", e["sign"], "", "—", f"{e['stop']}\n{stop}"]
    subject = e["subject_welcome"] if key == WELCOME else e["subject"]
    return send_mail(user.email, subject, "\n".join(parts), reply_to=current_app.config.get("CONTACT_EMAIL"),
                     headers={"List-Unsubscribe": f"<{stop}>"})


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
    digest, general = [], []
    course = students(today)
    targets = [(u, bs, False) for u, bs in course.items()]
    if current_app.config.get("ABSENCE_ALL_MEMBERS", True):
        targets += [(u, None, True) for u in away_members(today, {u.id for u in course})]
    from .signup_nudges import covers
    for user, batches, is_general in targets:
        if is_general and covers(user, today):      # her first two weeks have their own messages
            continue
        anchor = anchor_for(user, batches) if not is_general else local_day(last_activity(user))
        days = (today - anchor).days if anchor else None
        step = due_step(days, GENERAL_STEPS if is_general else STEPS)
        if not step:
            continue
        done = {r.step for r in AbsenceNudge.query.filter_by(user_id=user.id, anchor=anchor)}
        if REPLIED in done or any(s >= step for s in done if s > 0):
            continue
        row = _claim(user.id, anchor, step)
        if not row:
            continue
        result = _send(user, step, is_general)
        row.telegram_ok = result == bot.SENT
        row.email_ok = _email(user, step, is_general)
        if result == bot.UNREACHED and not row.email_ok:   # Telegram is down for now: the next round tries again
            db.session.delete(row)
            db.session.commit()
            continue
        db.session.commit()
        (general if is_general else digest).append((step, days, user, row.telegram_ok, row.email_ok))
    if digest or general:
        _post_digest(digest, general)
    return len(digest) + len(general)


def _handle(u):
    return f" @{u.profile.telegram_username}" if u.profile and u.profile.telegram_username else ""


def _post_digest(digest, general=()):
    from . import team
    lines = ["📋 متابعة الغياب اليوم"]
    names = {2: "يومين", 3: "3 أيام", 7: "أسبوع", 14: "أسبوعين"}
    for step in STEPS:
        group = [d for d in digest if d[0] == step]
        if not group:
            continue
        lines.append(f"\n• غياب {names[step]}:")
        for _, days, u, ok, mail in group:
            mark = "✅ وصلتها رسالة البوت" if ok else "✋ البوت ما وصلها، تواصلي معها بالخاص"
            if mail:
                mark += " · 📧 إيميل"
            lines.append(f"  - {u.full_name}{_handle(u)} ({days} يوم): {mark}")
    if general:
        reached = [g for g in general if g[3] or g[4]]
        manual = [g for g in general if not (g[3] or g[4])]
        lines.append(f"\n• عضوات المنصة (بدون كورس): {len(general)} وصلهن تذكير اليوم"
                     f" ({len(reached)} بالبوت أو الإيميل)")
        for _, days, u, *_ in manual[:15]:
            lines.append(f"  - {u.full_name}{_handle(u)} ({days} يوم): ✋ ما وصلها شي، تواصلي معها بالخاص لو أمكن")
        if len(manual) > 15:
            lines.append(f"  … و{len(manual) - 15} غيرهن")
    lines.append("\nقائمة طالبات الكورسات كاملة: لوحة الإدارة ← متابعة الغياب")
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
        row.telegram_ok = _send(user, WELCOME) == bot.SENT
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
    from .task_nudges import last_messages
    today = today or local_now().date()
    rows = []
    course = students(today, batches)
    task_msgs = last_messages([u.id for u in course])
    for user, bs in course.items():
        anchor = anchor_for(user, bs)
        days = (today - anchor).days if anchor else None
        last = (AbsenceNudge.query.filter(AbsenceNudge.user_id == user.id, AbsenceNudge.step != WELCOME)
                .order_by(AbsenceNudge.sent_at.desc()).first())
        rows.append({"user": user, "batches": bs, "days": days, "level": level(days), "last": last,
                     "task_msg": task_msgs.get(user.id),
                     "tasks_off": bool(user.profile and not (user.profile.telegram_reminders and user.profile.task_reminders)),
                     "linked": bool(user.profile and user.profile.telegram_chat_id),
                     "handle": user.profile.telegram_username if user.profile else None})
    rows.sort(key=lambda r: (-(r["days"] or 0), r["user"].full_name))
    return rows
