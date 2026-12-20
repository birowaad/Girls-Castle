"""Tower 2 self-study: a member studies a free course lesson alone and her minutes are recorded in her profile.

How it works
    On a Tower 2 lesson she presses "Start studying now". The server opens a StudySession (start time on the server).
    A small timer runs in her browser and counts only active time: it pauses while the page is hidden, and after
    IDLE_MINUTES without any touch, key or scroll it stops and asks "Are you still here?" (a playing video counts as
    active). When she presses "I finished" (or leaves the page) the browser sends ONE small request with the active
    seconds. Nothing is sent while the timer runs, so it suits slow networks.

Rules that keep the record honest
    - credited minutes = the smallest of: her active seconds, the real time on the server since the start, and
      MAX_SESSION_MINUTES;
    - under MIN_MINUTES counts nothing;
    - at most DAILY_CAP_MINUTES a day per course (by the time she finished, UTC day) (the rest of the day is still studying, it is just not counted);
    - one timer at a time: starting a new one closes the old one without minutes; a session is finished once.
    Castle points come from completing the lesson (app/points.py "points_lesson"), never from self-study minutes,
    so leaving a page open earns nothing (journey.points() leaves these minutes out).
"""
from sqlalchemy import func

from .extensions import db
from .models.base import utcnow

MIN_MINUTES = 3
MAX_SESSION_MINUTES = 90
DAILY_CAP_MINUTES = 60
IDLE_MINUTES = 5


def _day_start(now):
    return now.replace(hour=0, minute=0, second=0, microsecond=0)


def open_session(user_id):
    from .models import StudySession
    return (StudySession.query.filter_by(user_id=user_id, ended_at=None)
            .order_by(StudySession.started_at.desc()).first())


def today_minutes(user_id, program_id, now=None):
    from .models import StudySession
    now = now or utcnow()
    return int(db.session.query(func.coalesce(func.sum(StudySession.minutes), 0))
               .filter(StudySession.user_id == user_id, StudySession.program_id == program_id,
                       StudySession.ended_at >= _day_start(now)).scalar() or 0)


def today_left(user_id, program_id, now=None):
    return max(0, DAILY_CAP_MINUTES - today_minutes(user_id, program_id, now))


def start(user, lesson, now=None):
    """Open a timer for this lesson. Any timer still running for her is closed without minutes."""
    from .models import StudySession
    now = now or utcnow()
    for old in StudySession.query.filter_by(user_id=user.id, ended_at=None):
        old.ended_at = now
    s = StudySession(user_id=user.id, program_id=lesson.module.program_id, lesson_id=lesson.id, started_at=now)
    db.session.add(s)
    db.session.commit()
    return s


def finish(user, session_id, active_seconds, now=None):
    """Close her timer and credit the minutes the rules allow. Returns {minutes, reason, course_total, today_left}.
    reason: ok | short (under MIN_MINUTES) | cap (today's limit for this course reached) | closed (already finished
    or not hers)."""
    from .models import StudySession
    now = now or utcnow()
    s = db.session.get(StudySession, session_id)
    if s is None or s.user_id != user.id or s.ended_at is not None:
        return {"minutes": 0, "reason": "closed", "course_total": course_minutes(user.id).get(s.program_id, 0) if s else 0,
                "today_left": 0}
    try:
        active = max(0, int(float(active_seconds or 0)))
    except (TypeError, ValueError):
        active = 0
    elapsed = max(0, int((now - s.started_at).total_seconds()))
    minutes = min(active, elapsed, MAX_SESSION_MINUTES * 60) // 60
    left = today_left(user.id, s.program_id, now)
    reason = "ok"
    if minutes < MIN_MINUTES:
        minutes, reason = 0, "short"
    elif minutes > left:
        minutes, reason = left, "cap"
    s.ended_at, s.minutes = now, minutes
    db.session.commit()
    return {"minutes": minutes, "reason": reason, "course_total": course_minutes(user.id).get(s.program_id, 0),
            "today_left": max(0, left - minutes)}


def course_minutes(user_id):
    """{program_id: self-study minutes in total}."""
    from .models import StudySession
    rows = (db.session.query(StudySession.program_id, func.sum(StudySession.minutes))
            .filter(StudySession.user_id == user_id, StudySession.minutes > 0)
            .group_by(StudySession.program_id))
    return {pid: int(m or 0) for pid, m in rows}


def timed_items(user_id):
    """(start, minutes) of every counted self-study stretch, for her profile hours (journey._timed_items)."""
    from .models import StudySession
    return [(s, m) for s, m in db.session.query(StudySession.started_at, StudySession.minutes)
            .filter(StudySession.user_id == user_id, StudySession.minutes > 0)]


def total_minutes(user_id):
    return sum(m for _, m in timed_items(user_id))


def recent(user_id, limit=10):
    """Her latest counted self-study stretches, newest first."""
    from .models import StudySession
    return (StudySession.query.filter(StudySession.user_id == user_id, StudySession.minutes > 0)
            .order_by(StudySession.started_at.desc()).limit(limit).all())

