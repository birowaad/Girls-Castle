"""Her streaks (الحماس), counted in platform days (Riyadh, like the course's "today's tasks"):

- visit: days in a row she opened the castle. The flame at the top of every page.
- task:  days in a row she finished at least one lesson, task or challenge of a course.
    A task finished before its next-morning deadline (08:00 Sudan) belongs to the day it opened, so an evening student
    who sends it after midnight loses nothing. A day on which her running course opened nothing (Friday, for example)
    neither counts nor breaks the streak.

Winning a streak back (restore): she missed one or two days after a streak of at least MIN_RUN days. Up to
RETURN_DAYS days later she can win them back with castle points (Admin > Castle points sets the price of a day; the same
missed day in both streaks is paid once), at most MONTH_CAP days in MONTH_DAYS days. A day won back joins the days
around it but does not count itself.

Celebrations: a milestone (MILESTONES) opens one animated window on the next page where nothing is interrupted
(POP_PAGES), once in each streak. From WALL_FROM days in the castle it is also a moment on the wall of honour, for
members who show their name there. Streaks give no castle points, so the ranking stays about what she did.
"""
from datetime import timedelta

from flask import g, request, session

from .courses.tasks import LOCAL_OFFSET, local_day
from .extensions import db
from .models.base import utcnow

MILESTONES = (7, 14, 21, 30, 60, 100, 180, 365)
WALL_FROM = 21
MIN_RUN = 3
MAX_MISSED = 2
RETURN_DAYS = 3
MONTH_DAYS, MONTH_CAP = 30, 4
KINDS = ("visit", "task")
POP_PAGES = {"member.dashboard", "member.streak", "member.ranking", "member.done", "courses.course", "courses.well_done",
             "practice.well_done"}
ONE_DAY = timedelta(days=1)


def days_word(n, lang=None):
    """"7 أيام", "21 يومًا", "100 يوم" / "7 days"."""
    from .i18n import get_locale
    if (lang or get_locale()) != "ar":
        return f"{n} day" if n == 1 else f"{n} days"
    if n in (1, 2):
        return "يوم واحد" if n == 1 else "يومان"
    return f"{n} " + ("أيام" if 3 <= n % 100 <= 10 else "يومًا" if n % 100 > 10 else "يوم")


def milestone(n):
    """The highest milestone reached with n days (0 = none yet)."""
    return max((m for m in MILESTONES if m <= n), default=0)


# ---------------------------------------------------------------- the days
def remember_day(user, now=None):
    """She opened a page: today counts. Only real page views, not the small requests an open tab sends by itself."""
    accept = request.headers.get("Accept")
    if request.method != "GET" or (accept and "text/html" not in accept):
        return
    from .models import MemberDay
    today = local_day(now or utcnow())
    mark = f"{user.id}:{today.isoformat()}"
    if session.get("day") == mark:
        return
    try:
        if not MemberDay.query.filter_by(user_id=user.id, day=today, kind="visit").first():
            db.session.add(MemberDay(user_id=user.id, day=today, kind="visit"))
            db.session.flush()
            reached = milestone(run(*_visit_days(user.id), today)[0])
            if reached >= WALL_FROM:
                from .honor import celebrate
                celebrate(user, "days", reached)
            db.session.commit()
            g.new_day = True
        session["day"] = mark
    except Exception:        # two pages opened at the same moment: the other one wrote the day
        db.session.rollback()


def _stored(user_id):
    from .models import MemberDay
    out = {"visit": set(), "visit_fix": set(), "task_fix": set()}
    for day, kind in db.session.query(MemberDay.day, MemberDay.kind).filter(MemberDay.user_id == user_id):
        out[kind].add(day)
    return out


def _visit_days(user_id, stored=None):
    stored = stored or _stored(user_id)
    return stored["visit"], stored["visit_fix"].__contains__


def task_day(at, opened=None):
    """The day a finished task counts for (rule at the top). opened: when the task opened, if it had a date."""
    from .courses.week_plan import daily_due
    if opened is not None and opened <= at < daily_due(local_day(opened)):
        return local_day(opened)
    return local_day(at)


def _finished_days(user_id):
    from .models import Challenge, ChallengeEntry, Lesson, LessonProgress
    days = {task_day(at, opened) for at, opened in
            db.session.query(LessonProgress.completed_at, Lesson.publish_at).join(Lesson, Lesson.id == LessonProgress.lesson_id)
            .filter(LessonProgress.user_id == user_id, LessonProgress.status == "completed",
                    LessonProgress.completed_at.isnot(None))}
    days |= {local_day(at) for (at,) in
             db.session.query(ChallengeEntry.done_at).join(Challenge, Challenge.id == ChallengeEntry.challenge_id)
             .filter(ChallengeEntry.user_id == user_id, ChallengeEntry.status.in_(("done", "reviewed")),
                     ChallengeEntry.done_at.isnot(None), Challenge.program_id.isnot(None))}
    return days


def _rest_days(user_id, now):
    """day -> True when her course was running that day and opened nothing."""
    from .models import Batch, CourseModule, Enrollment, Lesson, PAID_ENROLLMENT
    seats = (db.session.query(Batch.program_id, Batch.start_date, Batch.end_date)
             .join(Enrollment, Enrollment.batch_id == Batch.id)
             .filter(Enrollment.user_id == user_id, Enrollment.status.in_(PAID_ENROLLMENT)).all())
    opened = {}
    for pid, at in (db.session.query(CourseModule.program_id, Lesson.publish_at)
                    .join(Lesson, Lesson.module_id == CourseModule.id)
                    .filter(CourseModule.program_id.in_([s[0] for s in seats] or [0]),
                            Lesson.publish_at.isnot(None), Lesson.publish_at <= now)):
        opened.setdefault(pid, set()).add(local_day(at))
    seats = [s for s in seats if opened.get(s[0])]       # a course without dates has no days off

    def rest(day):
        on = [pid for pid, start, end in seats if start <= day <= end]
        return bool(on) and not any(day in opened[pid] for pid in on)
    return rest


# ---------------------------------------------------------------- counting
def run(kept, bridged, last, pending=()):
    """(days in a row ending at `last`, the first day before them that broke the streak).
    bridged(day): True for a day that neither counts nor breaks. pending: days that are not over yet."""
    n, day = 0, last
    first = min(kept, default=None)
    while first is not None and day >= first:
        if day in kept:
            n += 1
        elif not bridged(day) and day not in pending:
            break
        day -= ONE_DAY
    return n, day


def _gap(kept, bridged, today, pending):
    """(her streak now, the missed days she can still win back, the streak she had before them)."""
    n, day = run(kept, bridged, today, pending)
    now_n, missed = n, []
    first = min(kept, default=None)
    while first is not None and day >= first and day not in kept:
        if not bridged(day):
            missed.append(day)
        day -= ONE_DAY
    if not missed or len(missed) > MAX_MISSED or (today - missed[0]).days > RETURN_DAYS:
        return now_n, [], 0
    before = run(kept, bridged, day)[0] if day in kept else 0
    return (now_n, missed, before) if before >= MIN_RUN else (now_n, [], 0)


def _row(user):
    from .models import MemberStreak
    row = db.session.get(MemberStreak, user.id)
    if row is None:
        row = MemberStreak(user_id=user.id, visit_best=0, task_best=0, visit_cheered=0, task_cheered=0)
        db.session.add(row)
    return row


def state(user, now=None):
    """Everything about her streaks, without writing: {"visit" / "task": {"n", "today", "next", "missed", "before"},
    "week": the last seven days, "tasks_on": she has a course task streak to show}."""
    from .courses.week_plan import daily_due
    now = now or utcnow()
    today = local_day(now)
    stored = _stored(user.id)
    visits, done, rest = stored["visit"], _finished_days(user.id), _rest_days(user.id, now)
    fixed = stored["task_fix"]
    pending = {today} | ({today - ONE_DAY} if now < daily_due(today - ONE_DAY) else set())
    out = {"today": today, "tasks_on": bool(done) or bool(_has_course(user.id, today))}
    for kind, kept, bridged, wait in (("visit", visits, stored["visit_fix"].__contains__, {today}),
                                      ("task", done, lambda d: d in fixed or rest(d), pending)):
        n, missed, before = _gap(kept, bridged, today, wait)
        out[kind] = {"n": n, "today": today in kept, "missed": missed, "before": before,
                     "next": next((m for m in MILESTONES if m > n), None)}
    out["week"] = [{"day": d, "is_today": d == today, "visit": d in visits, "visit_fix": d in stored["visit_fix"],
                    "task": d in done, "task_fix": d in fixed, "rest": d not in done and rest(d)}
                   for d in (today - timedelta(days=i) for i in range(6, -1, -1))]
    return out


def _has_course(user_id, today):
    from .models import Batch, Enrollment, PAID_ENROLLMENT
    return Enrollment.query.join(Batch, Batch.id == Enrollment.batch_id).filter(
        Enrollment.user_id == user_id, Enrollment.status.in_(PAID_ENROLLMENT), Batch.end_date >= today).first()


def update(user, st):
    """Keep her longest streaks, and forget the celebrations of a streak that is over. The caller commits."""
    row = _row(user)
    for kind in KINDS:
        n = st[kind]["n"]
        if n > getattr(row, f"{kind}_best"):
            setattr(row, f"{kind}_best", n)
        if milestone(n) < getattr(row, f"{kind}_cheered"):
            setattr(row, f"{kind}_cheered", milestone(n))
    return row


# ---------------------------------------------------------------- winning it back
def restore_offer(user, st, now=None):
    """What she can win back now: {"kinds", "days", "before" (the longest streak that returns), "cost"} or None."""
    from .models import MemberDay
    from .points import setting
    since = (now or utcnow()) - timedelta(days=MONTH_DAYS)
    used = {d for (d,) in db.session.query(MemberDay.day).filter(
        MemberDay.user_id == user.id, MemberDay.kind != "visit", MemberDay.created_at >= since)}
    broken = [k for k in KINDS if st[k]["missed"]]
    for kinds in ([broken] if len(broken) < 2 else [broken, ["visit"], ["task"]]):
        days = sorted({d for k in kinds for d in st[k]["missed"]})
        if days and len(used | set(days)) <= MONTH_CAP:
            return {"kinds": kinds, "days": days, "before": max(st[k]["before"] for k in kinds),
                    "cost": setting("streak_restore_points") * len(days)}
    return None


def restore(user, now=None):
    """Win the missed days back with her points. "ok", "none" (nothing to win back) or "short" (not enough points).
    The points and the days are saved together. The caller commits (a double press fails on the unique day)."""
    from .models import MemberDay
    from .points import spend
    st = state(user, now)
    offer = restore_offer(user, st, now)
    if not offer:
        return "none", None
    if spend(user, offer["cost"], "streak_restore") is None:
        return "short", offer
    row = _row(user)
    for kind in offer["kinds"]:
        for day in st[kind]["missed"]:
            db.session.add(MemberDay(user_id=user.id, day=day, kind=f"{kind}_fix"))
        # milestones celebrated before the break are not celebrated a second time
        setattr(row, f"{kind}_cheered", milestone(st[kind]["before"]))
    return "ok", offer


# ---------------------------------------------------------------- what the pages show
def for_shell(user):
    """The flame at the top of every page: {"n", "lit" (first page of the day), "offer", "party" (celebration)}."""
    today = local_day(utcnow())
    out = {"n": 0, "lit": g.get("new_day", False), "offer": False, "party": None}
    if request.method == "GET" and request.endpoint in POP_PAGES:
        st = state(user)
        row = update(user, st)
        out.update(n=st["visit"]["n"], offer=bool(restore_offer(user, st)), party=_celebration(st, row))
        try:
            db.session.commit()
        except Exception:    # two first pages at once
            db.session.rollback()
    else:
        out["n"] = run(*_visit_days(user.id), today, {today})[0]
    return out


def _celebration(st, row):
    """The course comes first; the other one waits for her next page."""
    for kind in ("task", "visit"):
        n = st[kind]["n"]
        reached = milestone(n)
        if reached > getattr(row, f"{kind}_cheered"):
            return {"kind": kind, "days": reached, "next": next((m for m in MILESTONES if m > n), None),
                    "left": next((m - n for m in MILESTONES if m > n), 0)}
    return None


def seen(user, kind):
    """The celebration was shown on her screen: do not show it again in this streak. The caller commits."""
    row = _row(user)
    setattr(row, f"{kind}_cheered", milestone(state(user)[kind]["n"]))
