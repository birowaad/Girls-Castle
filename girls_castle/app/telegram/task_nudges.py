"""Daily course tasks on Telegram: what opened today, kind cheers, and an offer of help when tasks pile up.

Who: students with a confirmed seat in a running batch who linked the bot and did not switch these messages off
(all reminders, or only the task ones: My Castle, or /tasks_off in the chat).

What she can get, never more than MAX_PER_DAY a day (an absence message that day counts too):

- "new"      soon after tasks open (from NEW_FROM in the morning): every task that opened, in one message, with its due time.
- "evening"  a soft evening nudge when some of today's tasks are still open.
- "done"     a cheer once everything that opened today is done.
- "help"     HELP_FROM or more earlier tasks are waiting: an offer of help instead of the evening nudge, with
             buttons she answers in the chat. Her answer opens a TaskHelpRequest, tells her trainer and the team
             group, and shows on Admin -> Follow-up. At most once every HELP_EVERY days.

Everything goes out in her own waking hours (MemberProfile.tz_offset, remembered from her browser). After
AWAY_DAYS away only the absence ladder (absence.py) writes to her. Every message is claimed in TaskNudge before it is
sent, so several server workers never send it twice.
"""
import html
from collections import namedtuple
from datetime import timedelta

from flask import current_app, url_for
from sqlalchemy.exc import IntegrityError

from ..courses.partners import partner_students
from ..courses.tasks import local_day
from ..courses.week_plan import daily_due, due_parts, plan_batch
from ..extensions import db
from ..models import (AbsenceNudge, CourseModule, Enrollment, Lesson, LessonProgress, MemberProfile, Role, TaskHelpRequest,
                      TaskNudge, User, ADMIN, SUPER_ADMIN)
from ..models.base import utcnow
from ..services import notify
from . import absence, bot, team

MAX_PER_DAY = 3
MAX_NEW = 2                          # "new" messages a day; tasks opened after that wait for the evening one
WAKING = (8, 22)                     # her local hours for any message...
NEW_FROM = 6                         # ...except "new", which can go out from this hour
EVENING = (18, 21)                   # her local hours for the evening nudge and the help offer
NEW_FOR = timedelta(hours=20)        # a task older than this is no longer announced as new
QUIET_GAP = timedelta(hours=3)       # no evening message this soon after another one
BACKLOG_DAYS = 14                    # how far back unfinished tasks count
HELP_FROM = 3
HELP_EVERY = 5                       # days
AWAY_DAYS = 7
KEEP_DAYS = 60
MAX_LISTED = 6
PARTNER = "partner"                  # "your partner is waiting" (courses/partner_away.py): outside the daily limit
OUTSIDE = (PARTNER, "streak", "friend", "signup", "level", "goal")   # kinds with their own limits: streak_nudges.py keeps under this one
TASK = "task"                        # TaskNudge.kind of a task already announced (not a message itself)
REASONS = ("tasks", "time")          # what she can ask for from the help offer

Task = namedtuple("Task", "id title_ar title_en slot kind publish_at due_at close_at starts_at batch_id program slug")

ICONS = {"live": "🎥", "presentation": "🎤", "shadowing": "🎧", "challenge": "🔥", "partner": "📞",
         "video": "🎬", "reading": "📖", "task": "✏️"}

TEXT = {
    "ar": {
        "new_one": "🌸 أهلًا يا {name}!\nنزلت ليكي مهمة جديدة في القلعة:",
        "new_many": "🌸 يا {name}، نزلت مهامك الجديدة في القلعة ({n}):",
        "yesterday": "👏 أول حاجة: أمس خلصتي كل مهامك، ما شاء الله عليكي!",
        "new_end": ("خطوة صغيرة اليوم بتقربك من طلاقتك 🤍",
                    "ابدئي بالأسهل، والباقي بيجي براهو 🌷",
                    "10 دقايق بتركيز أحسن من ساعة بتعب. نحنا معاكي ✨",
                    "ما محتاجة تكون مثالية، محتاجة بس تبدئي 🤍",
                    "صوتك اليوم أحسن من أمس، وبكرة أحسن من اليوم 🎙",
                    "كل مهمة بتخلصيها بترفع ليكي طابق جديد في قلعتك 🏰",
                    "خدي نفس، افتحي أول مهمة، وتوكلي على الله 🌸"),
        "due_today": "آخر موعد اليوم {time}", "due_tomorrow": "آخر موعد بكرة {time}",
        "due_day": "آخر موعد يوم {day} {time}", "at": "الساعة {time}", "more": "و{n} غيرها",
        "evening_some": "يا {name}، خلصتي {done} من {total} من مهام اليوم 👏\nباقي ليكي:",
        "evening_none": "مساء الخير يا {name} 🌙\nمهام اليوم لسه مستنياكي، وفي وقت كفاية:",
        "evening_end": ("اختاري واحدة بس وابدئي بيها، والقليل المستمر بيعمل فرق كبير 🤍",
                        "10 دقايق قبل النوم وبتقفلي يومك بإنجاز 🌷",
                        "ولو اليوم كان صعب، ولا يهمك. مهمة واحدة بتكفي ✨"),
        "done": ("🎉 يا {name}، خلصتي كل مهام اليوم!\nفخورين بيكي شديد. ارتاحي، تستاهلي 🤍",
                 "🏆 برافو يا {name}! مهام اليوم كلها تمت ✓\nالاستمرار دا هو سر الطلاقة، وانتي ماشة فيهو صاح 🌸",
                 "✨ يا {name}، يوم كامل من الإنجاز!\nكل يوم زي دا بيبني ليكي ثقة في صوتك. شكرًا على التزامك 🤍",
                 "👑 تم يا {name}! ولا مهمة باقية من مهام اليوم.\nالقلعة منورة بيكي، ونشوفك بكرة بنفس الهمة 🌷"),
        "live": "وما تنسي الحصة المباشرة الساعة {time} 🎥",
        "help": "يا {name} 🤍\nلاحظنا إنو في {n} {tasks} من الأيام الفاتت لسه مستنياكي.\n"
                "دا بيحصل لأي زول، وما في أي لوم. ما تشيلي الهم براك.\n\n"
                "حابة نساعدك؟ اختاري الأنسب ليكي:",
        "b_tasks": "🙋‍♀️ محتاجة مساعدة في المهام", "b_time": "⏳ وقتي ضيق، عايزة خطة أخف", "b_ok": "💪 تمام، بلحقها براي",
        "asked": "وصل طلبك لمدربتك وفريق الدورة 🤍\nبيتواصلوا معاكي قريب.\n\n"
                 "لو حابة توضحي أكتر (أي مهمة، أو أنسب وقت ليكي) اكتبيها هنا وبتوصلهم.",
        "already": "طلبك واصل من قبل، والفريق بيتواصل معاكي قريب 🤍\nلو في إضافة اكتبيها هنا.",
        "ok": "دي الروح يا {name}! 💪\nابدئي بأقدم مهمة، وواحدة واحدة بتلحقي. ولو احتجتي أي شي اكتبي لينا هنا 🤍",
        "gone": "الزر دا ما عاد شغال. لو محتاجة مساعدة اكتبي لينا هنا 🤍",
        "hint": "لإيقاف تذكيرات المهام فقط: /tasks_off",
        "off": "وقفنا تذكيرات المهام. تذكيرات الجلسات شغالة زي ما هي.\nلترجيعها: /tasks_on",
        "on": "رجعنا ليكي تذكيرات المهام 🌸\nلإيقافها: /tasks_off",
        "btn": "ابدئي الآن ✨",
        "days": ("الاثنين", "الثلاثاء", "الأربعاء", "الخميس", "الجمعة", "السبت", "الأحد"), "ampm": ("ص", "م"),
    },
    "en": {
        "new_one": "🌸 Hi {name}!\nA new task just opened for you at the Castle:",
        "new_many": "🌸 Hi {name}, your new tasks are open at the Castle ({n}):",
        "yesterday": "👏 First things first: you finished every task yesterday. Amazing!",
        "new_end": ("One small step today brings you closer to fluency 🤍",
                    "Start with the easiest one; the rest will follow 🌷",
                    "10 focused minutes beat a tired hour. We're with you ✨",
                    "It doesn't have to be perfect, you just have to start 🤍",
                    "Your voice today is better than yesterday 🎙",
                    "Every task you finish adds a floor to your castle 🏰",
                    "Take a breath, open the first task and go for it 🌸"),
        "due_today": "due today {time}", "due_tomorrow": "due tomorrow {time}", "due_day": "due {day} {time}", "at": "at {time}", "more": "and {n} more",
        "evening_some": "{name}, you've done {done} of {total} of today's tasks 👏\nStill open:",
        "evening_none": "Good evening, {name} 🌙\nToday's tasks are still waiting for you, and there is time:",
        "evening_end": ("Pick just one and start there. A little every day makes a big difference 🤍",
                        "10 minutes before bed and you close your day with a win 🌷",
                        "And if today was hard, that's OK. One task is enough ✨"),
        "done": ("🎉 {name}, you finished all of today's tasks!\nWe're so proud of you. Rest, you've earned it 🤍",
                 "🏆 Bravo, {name}! Today's tasks are all done ✓\nThis steady rhythm is the secret of fluency 🌸",
                 "✨ {name}, a full day of achievement!\nDays like this build confidence in your voice 🤍",
                 "👑 Done, {name}! Not one of today's tasks is left.\nSee you tomorrow with the same energy 🌷"),
        "live": "And don't forget the live session at {time} 🎥",
        "help": "{name} 🤍\nWe noticed {n} tasks from the past days are still waiting for you.\n"
                "It happens to everyone and there is no blame at all. You don't have to carry it alone.\n\n"
                "Would you like some help? Choose what suits you:",
        "b_tasks": "🙋‍♀️ I need help with the tasks", "b_time": "⏳ Short on time, a lighter plan please",
        "b_ok": "💪 I'm fine, I'll catch up",
        "asked": "Your trainer and the course team got your request 🤍\nThey will contact you soon.\n\n"
                 "To add details (which task, or your best time), write them here and they will reach the team.",
        "already": "We already have your request and the team will contact you soon 🤍\nTo add anything, write it here.",
        "ok": "That's the spirit, {name}! 💪\nStart with the oldest one and take them one by one. "
              "If you need anything, write to us here 🤍",
        "gone": "This button no longer works. If you need help, write to us here 🤍",
        "hint": "To stop task reminders only: /tasks_off",
        "off": "Task reminders are off. Session reminders stay on.\nTo turn them back on: /tasks_on",
        "on": "Task reminders are back on 🌸\nTo stop them: /tasks_off",
        "btn": "Start now ✨",
        "days": ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"), "ampm": ("AM", "PM"),
    },
}


# ---------------------------------------------------------------- her clock
def offset_of(profile):
    """Minutes east of UTC: what her browser last reported, otherwise Sudan or Riyadh by country."""
    if profile.tz_offset is not None:
        return profile.tz_offset
    return 120 if (profile.country or "").lower() == "sudan" else 180


def _clock(dt, lang):
    return f"{dt.hour % 12 or 12}:{dt.minute:02d} {TEXT[lang]['ampm'][dt.hour >= 12]}"


# ---------------------------------------------------------------- what is on her list
def _batch_tasks(batch, now):
    """The dated lessons this batch got in the last BACKLOG_DAYS, oldest first."""
    planned_for = plan_batch(batch.program)
    size = len(partner_students(batch))
    rows = (Lesson.query.join(CourseModule, CourseModule.id == Lesson.module_id)
            .filter(CourseModule.program_id == batch.program_id, Lesson.publish_at <= now,
                    Lesson.publish_at > now - timedelta(days=BACKLOG_DAYS))
            .order_by(Lesson.publish_at, CourseModule.position, Lesson.position, Lesson.id).all())
    out = []
    for ls in rows:
        if ls.week_no is not None and (planned_for is None or planned_for.id != batch.id):
            continue        # the weekly plan is dated for another batch
        if local_day(ls.publish_at) < batch.start_date or (ls.slot == "partner" and size < 2):
            continue
        out.append(Task(ls.id, ls.title_ar, ls.title_en, ls.slot, ls.kind, ls.publish_at, ls.due_at, ls.close_at(),
                        ls.live_session.starts_at if ls.live_session else None, batch.id, batch.program_id,
                        batch.program.slug))
    return out


def _still_open(task, now):
    """She can still do it. Live sessions are not "unfinished work": they happen at their hour."""
    return task.slot != "live" and not (task.close_at and now > task.close_at)


def backlog(tasks, done, joined, now):
    """Earlier tasks waiting for her: past their due date (or opened before today when there is none)."""
    today = local_day(now)
    return [t for t in tasks if t.id not in done and _still_open(t, now)
            and local_day(t.publish_at) >= local_day(joined.get(t.batch_id) or t.publish_at)
            and (t.due_at < now if t.due_at else local_day(t.publish_at) < today)]


# ---------------------------------------------------------------- messages
def _listing(tasks, lang, now, offset):
    tx, here, lines = TEXT[lang], timedelta(minutes=offset), []
    for t in tasks[:MAX_LISTED]:
        line = f"{ICONS.get(t.slot) or ICONS.get(t.kind, '✏️')} {html.escape(t.title_ar if lang == 'ar' else t.title_en)}"
        if t.slot == "live" and t.starts_at:
            line += " · " + tx["at"].format(time=_clock(t.starts_at + here, lang))
        elif t.due_at and t.due_at > now:
            due_day, at = due_parts(t.due_at, lang, offset)
            key = {0: "due_today", 1: "due_tomorrow"}.get((due_day - (now + here).date()).days, "due_day")
            line += " · " + tx[key].format(day=tx["days"][due_day.weekday()], time=at)
        lines.append(line)
    if len(tasks) > MAX_LISTED:
        lines.append(tx["more"].format(n=len(tasks) - MAX_LISTED))
    return "\n".join(lines)


def _link(tasks):
    if len(tasks) == 1:
        path = url_for("courses.lesson", lesson_id=tasks[0].id)
    elif len({t.slug for t in tasks}) == 1:
        path = url_for("courses.course", slug=tasks[0].slug)
    else:
        path = url_for("courses.mine")
    return bot.site_url() + path


def _pick(variants, user_id, day):
    return variants[(day.toordinal() + user_id) % len(variants)]


def _claim(user_id, day, kind, key, now, tasks=()):
    """Reserve the message (and the tasks it announces). None when another worker already has it."""
    row = TaskNudge(user_id=user_id, day=day, kind=kind, key=key, sent_at=now)
    db.session.add(row)
    for t in tasks:
        db.session.add(TaskNudge(user_id=user_id, day=day, kind=TASK, key=_task_key(t), sent_at=now))
    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        return None
    return row


def _task_key(t):
    """With the opening day, so the same lesson is announced again when it is reused for a later batch."""
    return f"{t.id}:{local_day(t.publish_at)}"


# ---------------------------------------------------------------- the round
def run_task_nudges(now=None):
    """One round of the background loop: at most one message per student. Returns how many were sent."""
    if not (current_app.config.get("TASK_NUDGES", True) and bot.enabled()):
        return 0
    now = now or utcnow()
    course = {u: bs for u, bs in absence.students(local_day(now)).items() if _wants(u.profile)}
    if not course:
        return 0
    TaskNudge.query.filter(TaskNudge.day < local_day(now) - timedelta(days=KEEP_DAYS)).delete()
    tasks_of = {b.id: _batch_tasks(b, now) for b in {b for bs in course.values() for b in bs}}
    ids = [u.id for u in course]
    done, sent, joined, away_msg = {}, {}, {}, {}
    for uid, lid, at in db.session.query(LessonProgress.user_id, LessonProgress.lesson_id, LessonProgress.completed_at).filter(
            LessonProgress.user_id.in_(ids), LessonProgress.status == "completed",
            LessonProgress.lesson_id.in_({t.id for ts in tasks_of.values() for t in ts} or {0})):
        done.setdefault(uid, {})[lid] = at
    for n in TaskNudge.query.filter(TaskNudge.user_id.in_(ids)):
        sent.setdefault(n.user_id, []).append((n.kind, n.key, n.day, n.sent_at))
    for e in Enrollment.query.filter(Enrollment.user_id.in_(ids), Enrollment.batch_id.in_(tasks_of)):
        joined.setdefault(e.user_id, {})[e.batch_id] = e.created_at
    for uid, at in db.session.query(AbsenceNudge.user_id, AbsenceNudge.sent_at).filter(
            AbsenceNudge.user_id.in_(ids), AbsenceNudge.telegram_ok.is_(True),
            AbsenceNudge.sent_at > now - timedelta(days=1)):
        away_msg.setdefault(uid, []).append(at)
    asked = {uid for (uid,) in db.session.query(TaskHelpRequest.user_id).filter(
        TaskHelpRequest.user_id.in_(ids), TaskHelpRequest.status == "open")}
    total = 0
    for user_id, batch_ids in [(u.id, [b.id for b in bs]) for u, bs in course.items()]:
        tasks = list({t.id: t for bid in batch_ids for t in tasks_of[bid]}.values())
        if tasks and _nudge(user_id, tasks, done.get(user_id, {}), sent.get(user_id, []), joined.get(user_id, {}),
                            away_msg.get(user_id, []), user_id in asked, now):
            total += 1
    db.session.commit()
    return total


def _wants(pr):
    return bool(pr and pr.telegram_chat_id and pr.telegram_reminders and pr.task_reminders)


def _nudge(user_id, tasks, done, sent, joined, away_msg, asked, now):
    """Choose and send the one message this student should get now, if any."""
    user = db.session.get(User, user_id)
    pr = user.profile
    here = timedelta(minutes=offset_of(pr))
    local = now + here
    day = local.date()
    if not min(NEW_FROM, WAKING[0]) <= local.hour < WAKING[1]:
        return False
    messages = [m for m in sent if m[0] not in (TASK,) + OUTSIDE]
    today = [m for m in messages if m[2] == day]
    away_today = [at for at in away_msg if (at + here).date() == day]
    if len(today) + len(away_today) >= MAX_PER_DAY:
        return False
    keys = {(m[0], m[1]) for m in sent}
    lang = absence.lang_of(user)
    tx, name = TEXT[lang], html.escape(user.first_name or user.full_name or "")

    fresh = [t for t in tasks if t.publish_at > now - NEW_FOR and t.id not in done and (TASK, _task_key(t)) not in keys
             and not (t.slot == "live" and t.starts_at and t.starts_at < now)]
    n_new = sum(1 for m in today if m[0] == "new")
    if fresh and n_new < MAX_NEW:
        if _away(user, now):
            return False
        text = tx["new_one" if len(fresh) == 1 else "new_many"].format(name=name, n=len(fresh))
        if _yesterday_uncheered(tasks, done, keys, now):
            text = tx["yesterday"] + "\n\n" + text
        text += "\n\n" + _listing(fresh, lang, now, offset_of(pr)) + "\n\n" + _pick(tx["new_end"], user_id, day)
        if not messages:
            text += "\n\n" + tx["hint"]
        return _deliver(user, now, day, "new", f"{day}:{n_new + 1}", text, [[(tx["btn"], _link(fresh))]], fresh)

    if local.hour < WAKING[0]:
        return False
    # everything that opened on the platform's day (Riyadh), live sessions aside
    todays = [t for t in tasks if local_day(t.publish_at) == local_day(now) and t.slot != "live"]
    left = [t for t in todays if t.id not in done]
    if todays and not left:
        key = str(local_day(now))
        if ("done", key) in keys:
            return False
        text = _pick(tx["done"], user_id, day).format(name=name)
        live = next((t for t in tasks if t.slot == "live" and t.starts_at and t.starts_at > now), None)
        if live:
            text += "\n\n" + tx["live"].format(time=_clock(live.starts_at + here, lang))
        return _deliver(user, now, day, "done", key, text)

    recent = [m[3] for m in messages] + away_msg
    if not EVENING[0] <= local.hour < EVENING[1] or away_today or any(at > now - QUIET_GAP for at in recent):
        return False
    if any(m[0] in ("evening", "help") for m in today) or _away(user, now):
        return False
    waiting = backlog(tasks, done, joined, now)
    offered = any(m[0] == "help" and m[2] > day - timedelta(days=HELP_EVERY) for m in messages)
    if len(waiting) >= HELP_FROM and not offered and not asked:
        buttons = [[(tx["b_" + r], "help:" + r)] for r in REASONS + ("ok",)]
        return _deliver(user, now, day, "help", str(day), tx["help"].format(
            name=name, n=len(waiting), tasks="مهام" if len(waiting) <= 10 else "مهمة"), buttons)
    # the last 24 hours rather than the Riyadh day: far to the west her evening falls after Riyadh's midnight
    open_now = [t for t in tasks if t.publish_at > now - timedelta(days=1) and t.slot != "live"]
    left = [t for t in open_now if t.id not in done and _still_open(t, now)]
    if not left:
        return False
    head = tx["evening_some" if len(left) < len(open_now) else "evening_none"].format(
        name=name, done=len(open_now) - len(left), total=len(open_now))
    text = head + "\n\n" + _listing(left, lang, now, offset_of(pr)) + "\n\n" + _pick(tx["evening_end"], user_id, day)
    return _deliver(user, now, day, "evening", str(day), text, [[(tx["btn"], _link(left))]])


def _away(user, now):
    last = absence.last_activity(user)
    return bool(last and (local_day(now) - local_day(last)).days >= AWAY_DAYS)


def _yesterday_uncheered(tasks, done, keys, now):
    """She finished all of yesterday's tasks by their deadline this morning, too late for the evening cheer."""
    y = local_day(now) - timedelta(days=1)
    mine = [t for t in tasks if local_day(t.publish_at) == y and t.slot != "live"]
    return bool(mine) and all(t.id in done and done[t.id] and done[t.id] <= daily_due(y) for t in mine) \
        and ("done", str(y)) not in keys


def _deliver(user, now, day, kind, key, text, buttons=None, tasks=()):
    chat_id = user.profile.telegram_chat_id
    row = _claim(user.id, day, kind, key, now, tasks)
    if row is None:
        return False
    result = bot.deliver(chat_id, text, rows=buttons)
    if result == bot.UNREACHED:      # Telegram is down for now: give the claim back, the next round tries again
        TaskNudge.query.filter(TaskNudge.user_id == user.id, TaskNudge.kind == TASK,
                               TaskNudge.key.in_([_task_key(t) for t in tasks])).delete()
        db.session.delete(row)
        db.session.commit()
        return False
    row.telegram_ok = result == bot.SENT
    db.session.commit()
    return True


def last_messages(user_ids):
    """{user_id: (TaskNudge, how many tasks it announced)}: her latest task message, for Admin -> Follow-up."""
    out = {}
    for row in (TaskNudge.query.filter(TaskNudge.user_id.in_(user_ids or [0]), TaskNudge.kind.notin_((TASK,) + OUTSIDE))
                .order_by(TaskNudge.sent_at, TaskNudge.id)):
        out[row.user_id] = row
    counts = dict(db.session.query(TaskNudge.user_id, db.func.count(TaskNudge.id)).filter(
        TaskNudge.kind == TASK, db.or_(*[db.and_(TaskNudge.user_id == r.user_id, TaskNudge.sent_at == r.sent_at)
                                         for r in out.values()])).group_by(TaskNudge.user_id)) if out else {}
    return {uid: (row, counts.get(uid, 0)) for uid, row in out.items()}


# ---------------------------------------------------------------- her answers in the chat
def set_wanted(profile, on):
    """/tasks_on and /tasks_off. Returns the reply."""
    profile.task_reminders = on
    if on:
        profile.telegram_reminders = True
    db.session.commit()
    return TEXT[absence.lang_of(profile.user)]["on" if on else "off"]


def answer_help(profile, choice):
    """She pressed a button under the help offer. Returns the reply."""
    user = profile.user
    tx = TEXT[absence.lang_of(user)]
    if choice == "ok":
        return tx["ok"].format(name=html.escape(user.first_name or user.full_name or ""))
    now = utcnow()
    batches = absence.students(local_day(now)).get(user, [])
    if choice not in REASONS or not batches:
        return tx["gone"]
    # lock her row so a double tap cannot open two requests
    db.session.query(MemberProfile.id).filter_by(id=profile.id).with_for_update().one()
    if TaskHelpRequest.query.filter_by(user_id=user.id, status="open").first():
        db.session.commit()
        return tx["already"]
    done = {lid for (lid,) in db.session.query(LessonProgress.lesson_id).filter_by(user_id=user.id, status="completed")}
    joined = {e.batch_id: e.created_at for e in Enrollment.query.filter_by(user_id=user.id)}
    waiting = {b: len(backlog(_batch_tasks(b, now), done, joined, now)) for b in batches}
    batch = max(batches, key=lambda b: waiting[b])
    req = TaskHelpRequest(user_id=user.id, batch_id=batch.id, reason=choice, waiting=waiting[batch])
    db.session.add(req)
    _tell_team(req, user, profile, batch)
    db.session.commit()
    return tx["asked"]


STAFF_TEXT = {
    "ar": {"head": "🤝 طلب مساعدة من طالبة", "tasks": "محتاجة مساعدة في المهام", "time": "وقتها ضيق وعايزة خطة أخف",
           "waiting": "مهام متراكمة: {n}", "end": "تواصلي معها بالخاص، ثم اضغطي «تم التواصل» في: لوحة الإدارة ← متابعة الغياب",
           "btn": "افتحي الطلبات"},
    "en": {"head": "🤝 A student asked for help", "tasks": "She needs help with the tasks",
           "time": "She is short on time and would like a lighter plan", "waiting": "Tasks waiting: {n}",
           "end": "Write to her privately, then mark the request done in Admin → Absence follow-up", "btn": "Open requests"},
}


def _staff_text(req, user, profile, batch, lang):
    tx = STAFF_TEXT[lang]
    program = batch.program.name_ar if lang == "ar" else batch.program.name_en
    handle = f" @{profile.telegram_username}" if profile.telegram_username else ""
    if (profile.telegram_username or "").startswith("+"):
        handle = f" {profile.telegram_username}"
    return "\n".join([tx["head"], f"{user.full_name}{handle}", f"{program} · {batch.name}", tx[req.reason],
                      tx["waiting"].format(n=req.waiting), "", tx["end"]])


def _tell_team(req, user, profile, batch):
    """Her trainer (site notification, and Telegram if linked) and the team group. The admins get a site
    notification when one of those two is missing."""
    path = url_for("admin.follow_up") + "#help"
    in_group = team.alert("courses", _staff_text(req, user, profile, batch, "ar"))
    trainer = batch.instructor.user if batch.instructor else None
    people = [trainer] if trainer else []
    if not (in_group and trainer):
        people += (User.query.join(Role, Role.id == User.role_id)
                   .filter(Role.name.in_((ADMIN, SUPER_ADMIN)), User.is_active_account.is_(True)).all())
    for p in {p.id: p for p in people}.values():
        notify(p.id, "notif.task_help", path, name=user.full_name, n=req.waiting)
    if trainer and trainer.profile and trainer.profile.telegram_chat_id and trainer.profile.telegram_reminders:
        lang = absence.lang_of(trainer)
        bot.send(trainer.profile.telegram_chat_id, html.escape(_staff_text(req, user, profile, batch, lang)),
                 (STAFF_TEXT[lang]["btn"], bot.site_url() + path))


def open_requests(batches):
    """Unanswered help requests of these batches, oldest first (Admin -> Follow-up)."""
    return (TaskHelpRequest.query.filter(TaskHelpRequest.status == "open",
                                         TaskHelpRequest.batch_id.in_([b.id for b in batches] or [0]))
            .order_by(TaskHelpRequest.created_at).all())
