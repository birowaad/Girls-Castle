"""The course's weekly plan: the trainer sets the week once, then fills each week's content in one form.

The template (Program.week_plan, JSON) says which day holds which task:

    presentation  opens on one day (Saturday) and is due on another (Thursday morning); she records it, the trainer marks it
                  (its name on the site is "الملخص" / "Summary"; only the slot value kept the old word)
    shadowing     a video on each chosen day (Sunday and Tuesday)
    challenge     a short daily recording on each chosen day; its length comes from the minute ladder
                  ("1-2:2, 3-4:3, 5-6:4, 7+:5" = weeks 1-2 two minutes, weeks 3-4 three ... ) and it counts as done
                  by itself once her recording is that long

Each filled task is an ordinary Lesson in the module "Week N", tagged with week_no / weekday / slot. Its open date
(publish_at) and due date (due_at) are worked out from the start date of the batch the trainer picks, so the same
course is reused for the next batch by picking the new batch: nothing has to be scheduled again.

Weeks run Saturday to Friday. Week 1 is the week holding the batch's start date (days before it open on the start
date). Opening times are the platform's day (Riyadh); the database keeps UTC.

Deadlines are at 08:00 Sudan time (most students are there): the summary on its due day, every other task on the
morning after the day it opens.
"""
import json
import re
from datetime import date, datetime, time, timedelta

from ..extensions import db
from ..events.timing import DEFAULT_OFFSET, SUDAN_OFFSET, clock, to_local
from .tasks import LOCAL_OFFSET, local_day

SAT_FIRST = [5, 6, 0, 1, 2, 3, 4]          # Python weekday numbers, Saturday first
SLOTS = ("live", "presentation", "shadowing", "challenge", "partner")
DUE_AT = "08:00"                           # Sudan time, for every deadline
LATE_GRACE = timedelta(days=7)             # a late task can still be sent this long after its due date
MAX_WEEKS = 16
UPLOAD_MB = 200                            # pictures / files added to a task in the week form (videos: use YouTube)
MIN_RECORD = 5                             # seconds: shorter recordings are refused (an accidental tap)

DEFAULT = {
    "pres_open": 5, "pres_due": 3,         # Saturday -> Thursday
    "shadow_days": [6, 1],                 # Sunday, Tuesday
    "challenge_days": [5, 6, 0, 1, 2, 3],  # Saturday to Thursday
    "ladder": "1-2:2, 3-4:3, 5-6:4, 7+:5",
    "partner_days": [5, 6, 0, 1, 2, 3],    # the daily partner call (new partners every day, app/courses/partners.py)
    "partner_minutes": 10,                 # done once she has talked this long in the pair's room
    "live_days": [2],                      # live sessions with the trainer (Wednesday)
    "live_at": "20:00",                    # Riyadh
    "live_minutes": 60,
    "at": "08:00",                         # opening time (Riyadh)
    "weeks": None,                         # None = Program.duration_weeks
    "batch_id": None,                      # the batch the dates follow
}


# ---------------------------------------------------------------- the template
def load(program):
    plan = dict(DEFAULT)
    try:
        plan.update(json.loads(program.week_plan or "{}"))
    except (ValueError, TypeError):
        pass
    if not plan.get("weeks"):
        plan["weeks"] = max(1, min(MAX_WEEKS, program.duration_weeks or 6))
    return plan


def store(program, plan):
    program.week_plan = json.dumps({k: plan.get(k) for k in DEFAULT}, ensure_ascii=False)


def _days(values):
    out = []
    for v in values:
        try:
            d = int(v)
        except (TypeError, ValueError):
            continue
        if 0 <= d <= 6 and d not in out:
            out.append(d)
    return sorted(out, key=SAT_FIRST.index)


def update_template(program, form):
    """Save the template from the admin form. Returns a list of error translation keys (empty = saved)."""
    plan, errors = load(program), []
    pres_open, pres_due = _days([form.get("pres_open")]), _days([form.get("pres_due")])
    if pres_open:
        plan["pres_open"] = pres_open[0]
    if pres_due:
        plan["pres_due"] = pres_due[0]
    plan["shadow_days"] = _days(form.getlist("shadow_days"))
    plan["challenge_days"] = _days(form.getlist("challenge_days"))
    plan["partner_days"] = _days(form.getlist("partner_days"))
    plan["live_days"] = _days(form.getlist("live_days"))
    for key, lo, hi in (("partner_minutes", 3, 60), ("live_minutes", 15, 180)):
        v = form.get(key, type=int)
        if v:
            plan[key] = max(lo, min(hi, v))
    try:
        plan["live_at"] = time.fromisoformat(form.get("live_at") or plan["live_at"]).strftime("%H:%M")
    except ValueError:
        errors.append("wp.bad_time")
    ladder = (form.get("ladder") or "").strip()
    if parse_ladder(ladder)[1] or not parse_ladder(ladder)[0]:
        errors.append("wp.bad_ladder")
    else:
        plan["ladder"] = ladder
    try:
        plan["at"] = time.fromisoformat(form.get("at") or "08:00").strftime("%H:%M")
    except ValueError:
        errors.append("wp.bad_time")
    weeks = form.get("weeks", type=int)
    if weeks:
        plan["weeks"] = max(1, min(MAX_WEEKS, weeks))
    if not errors:
        store(program, plan)
    return errors


def parse_ladder(text):
    """"1-2:2, 3-4:3, 7+:5" -> ([(first week, last week or None, minutes)], bad parts)."""
    rows, bad = [], []
    for part in re.split(r"[,\n،]+", text or ""):
        part = part.strip()
        if not part:
            continue
        m = re.fullmatch(r"(\d{1,2})\s*(?:-\s*(\d{1,2})|(\+))?\s*:\s*(\d{1,2})", part)
        if not m:
            bad.append(part)
            continue
        lo = int(m.group(1))
        hi = None if m.group(3) else int(m.group(2) or lo)
        minutes = int(m.group(4))
        if lo < 1 or (hi is not None and hi < lo) or not 1 <= minutes <= 15:
            bad.append(part)
            continue
        rows.append((lo, hi, minutes))
    return rows, bad


def ladder_minutes(plan, week_no):
    rows = parse_ladder(plan.get("ladder"))[0] or parse_ladder(DEFAULT["ladder"])[0]
    for lo, hi, minutes in rows:
        if week_no >= lo and (hi is None or week_no <= hi):
            return minutes
    return rows[-1][2] if week_no > rows[-1][0] else rows[0][2]


def day_slots(plan, weekday):
    """The task kinds of one weekday, in the order they appear."""
    out = []
    if weekday in plan.get("live_days", []):
        out.append("live")
    if weekday == plan["pres_open"]:
        out.append("presentation")
    if weekday in plan["shadow_days"]:
        out.append("shadowing")
    if weekday in plan["challenge_days"]:
        out.append("challenge")
    if weekday in plan.get("partner_days", []):
        out.append("partner")
    return out


# ---------------------------------------------------------------- dates
def week_saturday(start):
    return start - timedelta(days=(start.weekday() - 5) % 7)


def slot_day(start, week_no, weekday):
    d = week_saturday(start) + timedelta(days=7 * (week_no - 1) + SAT_FIRST.index(weekday))
    return max(d, start)


def to_utc(day, hhmm):
    return datetime.combine(day, time.fromisoformat(hhmm)) - LOCAL_OFFSET


def due_utc(day):
    """The deadline moment (UTC) of a due day."""
    return datetime.combine(day, time.fromisoformat(DUE_AT)) - timedelta(minutes=SUDAN_OFFSET)


def daily_due(day):
    """The deadline (UTC) of a daily task that opened on this day: the next morning."""
    return due_utc(day + timedelta(days=1))


def due_parts(dt, lang, offset=None):
    """(date, time text) of a deadline (UTC) for a member whose zone is `offset` (None = not known). Sudan time comes
    first, then her own (or Makkah time). Where it falls on another date for her, only her own time is given."""
    ar = lang == "ar"
    sudan, other = to_local(dt, SUDAN_OFFSET), to_local(dt, DEFAULT_OFFSET if offset is None else offset)
    if other == sudan:
        return sudan.date(), clock(sudan, lang)
    name = ("بتوقيت مكة" if ar else "Makkah time") if offset is None else ("بتوقيتك" if ar else "your time")
    second = f"{clock(other, lang)} {name}"
    if other.date() != sudan.date():
        return other.date(), second
    return sudan.date(), f"{clock(sudan, lang)} {'بتوقيت السودان' if ar else 'Sudan time'} ({second})"


def due_text(dt):
    """A deadline (UTC) for the pages, in the visitor's language and zone: Sunday 27 December 2026, 8:00 AM."""
    from flask import request
    from ..events.timing import parse_offset
    from ..i18n import format_date, get_locale, translate
    lang = get_locale()
    day, at = due_parts(dt, lang, parse_offset(request.cookies.get("tzo")))
    return f"{translate(f'day.{day.weekday()}', lang)} {format_date(day, lang=lang)}{'،' if lang == 'ar' else ','} {at}"


def lesson_dates(plan, start, ls):
    """(publish_at, due_at) in UTC for a planned lesson, from the batch's start date."""
    opens = slot_day(start, ls.week_no, ls.weekday)
    if ls.slot == "presentation":
        gap = (plan["pres_due"] - opens.weekday()) % 7 or 7     # the first due day after it opens
        due = due_utc(opens + timedelta(days=gap))
    else:
        due = daily_due(opens)
    return to_utc(opens, plan["at"]), due


def live_start(plan, start, ls):
    """When a live session starts (UTC)."""
    return to_utc(slot_day(start, ls.week_no, ls.weekday), plan.get("live_at") or DEFAULT["live_at"])


def sync_live(plan, batch, ls):
    """Create or update the batch's Session for a live-session lesson: its time, length and join link (the course's
    join page, which opens the platform room or the trainer's external link)."""
    from flask import url_for
    from ..models import Session
    sess = ls.live_session if ls.session_id else None
    if sess is None or sess.batch_id != batch.id:
        sess = Session(batch_id=batch.id, kind="lesson")
        db.session.add(sess)
    sess.title = ls.title_ar[:160]
    sess.topic = (ls.body_ar or "")[:200] or None
    sess.starts_at = live_start(plan, batch.start_date, ls)
    sess.duration_minutes = plan.get("live_minutes") or DEFAULT["live_minutes"]
    db.session.flush()
    try:
        sess.meeting_url = url_for("courses.live_join", lesson_id=ls.id)
    except RuntimeError:            # outside a request (scripts)
        sess.meeting_url = f"/courses/live/{ls.id}"
    ls.session_id = sess.id
    return sess


def _date_lesson(plan, batch, ls, now):
    opens, due = lesson_dates(plan, batch.start_date, ls)
    # saving the plan again never makes an already open task late: a deadline that would now be in the past is left as is
    if not (ls.due_at and due <= now and ls.publish_at and local_day(ls.publish_at) == local_day(opens)):
        ls.due_at = due
    ls.publish_at = opens
    ls.release_notified = ls.publish_at <= now
    if ls.slot == "live":
        sync_live(plan, batch, ls)


def planned_lessons(program):
    from ..models import Lesson, CourseModule
    return (Lesson.query.join(CourseModule, CourseModule.id == Lesson.module_id)
            .filter(CourseModule.program_id == program.id, Lesson.week_no.isnot(None), Lesson.slot.isnot(None))
            .order_by(Lesson.week_no, Lesson.position).all())


def apply_dates(program, batch, now=None):
    """Give every planned lesson its open and due date for this batch. Returns how many lessons were dated."""
    from ..models.base import utcnow
    now = now or utcnow()
    plan = load(program)
    n = 0
    for ls in planned_lessons(program):
        _date_lesson(plan, batch, ls, now)
        n += 1
    return n


def plan_batch(program, plan=None):
    from ..models import Batch
    plan = plan or load(program)
    b = db.session.get(Batch, plan.get("batch_id")) if plan.get("batch_id") else None
    return b if b and b.program_id == program.id else None


# ---------------------------------------------------------------- filling a week
def week_module(program, week_no, create=True):
    from ..models import CourseModule
    for ls in planned_lessons(program):
        if ls.week_no == week_no:
            return ls.module
    title = f"Week {week_no}"
    m = CourseModule.query.filter_by(program_id=program.id, title_en=title).first()
    if m or not create:
        return m
    m = CourseModule(program_id=program.id, title_en=title, title_ar=f"الأسبوع {week_no}", position=week_no)
    db.session.add(m)
    db.session.flush()
    return m


def week_lessons(program, week_no):
    """{(slot, weekday): lesson} for one week."""
    return {(ls.slot, ls.weekday): ls for ls in planned_lessons(program) if ls.week_no == week_no}


def _titles(slot, weekday, week_no, minutes, given):
    from ..i18n import translate
    day_ar, day_en = translate(f"day.{weekday}", "ar"), translate(f"day.{weekday}", "en")
    if slot == "presentation":
        base_ar, base_en = f"ملخص الأسبوع {week_no}", f"Week {week_no} summary"
    elif slot == "shadowing":
        base_ar, base_en = f"شادوينق {day_ar}", f"Shadowing · {day_en}"
    elif slot == "partner":
        base_ar, base_en = f"مكالمة الرفيقة · {day_ar}", f"Partner call · {day_en}"
    elif slot == "live":
        base_ar, base_en = f"حصة مباشرة · {day_ar}", f"Live session · {day_en}"
    else:
        base_ar, base_en = f"تحدي {day_ar} · {minutes} د", f"{day_en} challenge · {minutes} min"
    if given:
        return f"{base_ar}: {given}"[:200], f"{base_en}: {given}"[:200]
    return base_ar, base_en


def save_week(program, week_no, form):
    """Create or update the week's lessons from the form. Empty boxes leave a lesson out (or keep one already sent
    in by students). Returns {"saved": n, "errors": [translation keys]}."""
    from ..models import Lesson, LessonProgress
    plan = load(program)
    have = week_lessons(program, week_no)
    minutes = ladder_minutes(plan, week_no)
    saved, errors, module, done = 0, [], None, {}
    for weekday in SAT_FIRST:
        for slot in day_slots(plan, weekday):
            key = f"{slot}_{weekday}"
            title = (form.get(f"{key}_title") or "").strip()[:120]
            text = (form.get(f"{key}_text") or "").strip()[:4000]
            url = (form.get(f"{key}_url") or "").strip()[:500]
            ls = have.get((slot, weekday))
            keep = form.get(f"{key}_keep") == "1" or bool(ls and ls.files)   # a picture / file was added to it
            if not (title or text or url or keep):
                if ls and not LessonProgress.query.filter_by(lesson_id=ls.id).first():
                    if ls.live_session is not None and not ls.live_session.attendance:
                        db.session.delete(ls.live_session)
                    db.session.delete(ls)
                continue
            if url and not url.startswith("https://"):
                errors.append("v.url")
                continue
            if slot == "shadowing" and not url and not keep:
                errors.append("wp.need_video")
                continue
            if module is None:
                module = week_module(program, week_no)
            ls = ls or Lesson(module_id=module.id, week_no=week_no, weekday=weekday, slot=slot)
            ls.title_ar, ls.title_en = _titles(slot, weekday, week_no, minutes, title)
            ls.body_ar = ls.body_en = text or None
            ls.video_url = url or None
            ls.position = SAT_FIRST.index(weekday) * 10 + SLOTS.index(slot)
            if slot == "shadowing":
                ls.kind, ls.review_mode, ls.record_seconds = "video", None, None
            elif slot in ("partner", "live"):    # done by itself: talk time in the pair's room / attendance
                ls.kind, ls.review_mode, ls.record_seconds = ("task" if slot == "partner" else "reading"), None, None
            elif slot == "presentation":
                ls.kind, ls.review_mode, ls.record_seconds = "task", "teacher", 0
            else:
                ls.kind, ls.review_mode, ls.record_seconds = "task", None, minutes * 60
            if ls.publish_at is None:          # hidden until a batch gives it a date
                from ..telegram_import import HOLD_DATE
                ls.publish_at = HOLD_DATE
            db.session.add(ls)
            saved += 1
            done[key] = ls
    db.session.flush()
    batch = plan_batch(program, plan)
    if batch:
        for ls in week_lessons(program, week_no).values():
            _date_lesson(plan, batch, ls, _now())
    return {"saved": saved, "errors": sorted(set(errors)), "ids": {k: ls.id for k, ls in done.items()}}


def _now():
    from ..models.base import utcnow
    return utcnow()


def overview(program, plan=None):
    """[{"week", "filled", "slots", "starts"}] for the week tabs."""
    plan = plan or load(program)
    per_week = sum(len(day_slots(plan, d)) for d in SAT_FIRST)
    batch = plan_batch(program, plan)
    counts = {}
    for ls in planned_lessons(program):
        counts[ls.week_no] = counts.get(ls.week_no, 0) + 1
    out = []
    for n in range(1, plan["weeks"] + 1):
        starts = slot_day(batch.start_date, n, 5) if batch else None
        out.append({"week": n, "filled": counts.get(n, 0), "slots": per_week, "starts": starts})
    return out


def today_week(program, today=None):
    """The week number the batch is in today (1 before it starts), for opening the right tab."""
    batch = plan_batch(program)
    if not batch:
        return 1
    today = today or date.today()
    n = (today - week_saturday(batch.start_date)).days // 7 + 1
    return max(1, min(load(program)["weeks"], n))
