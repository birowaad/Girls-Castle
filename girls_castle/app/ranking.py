"""The castle points ranking: all the members (this month, or since they joined) and the students of each batch.

- castle(): the same points as on her own page (journey.points), counted for everybody with a few grouped queries
  instead of one member at a time. tests/test_ranking.py checks that both always give the same number. "This month"
  counts what she did since the 1st; the weekly membership points are only in the total.
- course(): what her batch earned in the course itself: lessons, tasks, challenges and live sessions attended.

What shows, like the wall of honour (honor.board): the top places only, first name and picture, members who show their
name there (MemberProfile.show_on_honor). Nobody else's place is told, only how many points she needs to enter the list,
so the page never says how many students a course has (courses/pulse.py keeps that private too).
"""
from sqlalchemy import func

from .extensions import db
from .honor import board, month_bounds
from .models.base import utcnow

COURSE_TOP = 5


def _count(col, *where, since=None, at=None, distinct=None):
    """{user_id: rows}; since: only rows whose `at` is not older."""
    q = db.session.query(col, func.count(distinct if distinct is not None else 1)).filter(*where)
    if since is not None:
        q = q.filter(at >= since)
    return {u: n for u, n in q.group_by(col) if u}


def _lesson_counts(since=None, program_id=None):
    """({user: lessons}, {user: tasks}, {user: late tasks}) completed."""
    from .models import CourseModule, Lesson, LessonProgress as LP
    q = (db.session.query(LP.user_id, Lesson.kind, LP.is_late, func.count(LP.id))
         .join(Lesson, Lesson.id == LP.lesson_id).filter(LP.status == "completed"))
    if since is not None:
        q = q.filter(func.coalesce(LP.completed_at, LP.updated_at) >= since)
    if program_id:
        q = q.join(CourseModule, CourseModule.id == Lesson.module_id).filter(CourseModule.program_id == program_id)
    lessons, tasks, late = {}, {}, {}
    for uid, kind, is_late, n in q.group_by(LP.user_id, Lesson.kind, LP.is_late):
        box = tasks if kind == "task" else lessons
        box[uid] = box.get(uid, 0) + n
        if kind == "task" and is_late:
            late[uid] = late.get(uid, 0) + n
    return lessons, tasks, late


def _challenges(since=None, program_id=None):
    from .models import Challenge, ChallengeEntry as CE
    where = [CE.status.in_(("done", "reviewed"))]
    if program_id:
        where.append(CE.challenge_id.in_(db.session.query(Challenge.id).filter(Challenge.program_id == program_id)))
    return _count(CE.user_id, *where, since=since, at=CE.done_at)


def _events(since, now):
    """{user: events she took part in}, by the rules of journey.contribution(): joined or hosted; a course event with a
    voice room and a tower challenge session only when she was really there."""
    from .models import Event, EventRSVP, VoiceSession
    from .tower2_courses import ATTEND_SECONDS
    from .tower_challenge import _needed, _voice_seconds
    q = Event.query.filter(Event.starts_at <= now)
    if since is not None:
        q = q.filter(Event.starts_at >= since)
    events = {e.id: e for e in q}
    pairs = {(eid, uid) for eid, uid in db.session.query(EventRSVP.event_id, EventRSVP.user_id) if eid in events}
    pairs |= {(e.id, e.created_by_id) for e in events.values() if e.tower_card_id is None}
    tower = [e for e in events.values() if e.tower_card_id is not None]
    pairs |= {(eid, uid) for (eid, uid), secs in _voice_seconds(tower).items() if secs >= _needed(events[eid])}
    course = {e.room_id: e.id for e in events.values() if e.program_id is not None and e.room_id is not None}
    if course:
        there = {(course[r], uid) for r, uid, secs in
                 db.session.query(VoiceSession.room_id, VoiceSession.user_id, func.sum(VoiceSession.seconds))
                 .filter(VoiceSession.room_id.in_(list(course)), VoiceSession.seconds > 0)
                 .group_by(VoiceSession.room_id, VoiceSession.user_id) if (secs or 0) >= ATTEND_SECONDS}
        pairs = {(eid, uid) for eid, uid in pairs if eid not in course.values() or (eid, uid) in there}
    out = {}
    for _, uid in pairs:
        out[uid] = out.get(uid, 0) + 1
    return out


def _minutes(since, now):
    """{user: practice minutes}, like journey._timed_items() without self-study (it earns no points)."""
    from .models import Attendance, ChallengeEntry, Event, EventRSVP, Session, VoiceSession
    from .journey import _ended
    from .services import PRESENT
    out = {}

    def add(uid, m):
        out[uid] = out.get(uid, 0) + m

    def recent(q, at):
        return q.filter(at >= since) if since is not None else q
    for uid, start, mins in recent(db.session.query(Attendance.user_id, Session.starts_at, Session.duration_minutes)
                                   .join(Session, Session.id == Attendance.session_id)
                                   .filter(Attendance.status.in_(PRESENT), Session.starts_at <= now), Session.starts_at):
        if _ended(start, mins or 60, now):
            add(uid, mins or 60)
    outside = {e.id: e for e in recent(Event.query.filter(Event.room_id.is_(None), Event.starts_at <= now), Event.starts_at)
               if _ended(e.starts_at, e.duration_minutes or 45, now)}
    who = {(e.id, e.created_by_id) for e in outside.values()}
    who |= {(eid, uid) for eid, uid in db.session.query(EventRSVP.event_id, EventRSVP.user_id) if eid in outside}
    for eid, uid in who:
        add(uid, outside[eid].duration_minutes or 45)
    for uid, secs in recent(db.session.query(VoiceSession.user_id, func.sum(VoiceSession.seconds))
                            .filter(VoiceSession.seconds > 0), VoiceSession.started_at).group_by(VoiceSession.user_id):
        add(uid, secs / 60)
    for e in recent(ChallengeEntry.query.options(db.joinedload(ChallengeEntry.challenge))
                    .filter(ChallengeEntry.status.in_(("done", "reviewed")), ChallengeEntry.done_at.isnot(None)),
                    ChallengeEntry.done_at):
        add(e.user_id, e.practice_minutes())
    return {uid: int(m + 1e-6) for uid, m in out.items()}


def castle_points(since=None, now=None):
    """{user_id: points earned} since a moment (None = everything)."""
    from .journey import points
    from .models import Attendance, CirclePost, Comment, Post, ProgressRecord, Session, User
    from .services import PRESENT
    now = now or utcnow()
    lessons, tasks, late = _lesson_counts(since)
    hall = (CirclePost.batch_id.is_(None), CirclePost.is_hidden.is_(False))
    sessions = db.session.query(Attendance.user_id, func.count(Attendance.id)).filter(Attendance.status.in_(PRESENT))
    if since is not None:
        sessions = sessions.join(Session, Session.id == Attendance.session_id).filter(Session.starts_at >= since)
    parts = {
        "sessions": dict(sessions.group_by(Attendance.user_id).all()), "events": _events(since, now),
        "minutes": _minutes(since, now), "lessons": lessons, "tasks": tasks, "late_tasks": late,
        "challenges": _challenges(since),
        "activities": _count(ProgressRecord.user_id, since=since, at=ProgressRecord.created_at),
        "posts": _count(Post.author_id, since=since, at=Post.created_at),
        "comments": _count(Comment.author_id, since=since, at=Comment.created_at),
        "hall": _count(CirclePost.author_id, *hall, CirclePost.parent_id.is_(None), since=since, at=CirclePost.created_at),
        "replies": _count(CirclePost.author_id, *hall, CirclePost.parent_id.isnot(None), since=since, at=CirclePost.created_at),
    }
    joined = dict(db.session.query(User.id, User.created_at)) if since is None else {}
    out = {}
    for uid in set(joined).union(*parts.values()):
        s = {k: v.get(uid, 0) for k, v in parts.items()}
        out[uid] = points(dict(s, attended=s["sessions"] + s["events"], posts=s["posts"] + s["hall"],
                               comments=s["comments"] + s["replies"],
                               days=max(0, (now - (joined.get(uid) or now)).days)))
    return out


def castle_minutes(since, now=None):
    """{user_id: practice minutes since a moment}, the same number as on her own page (journey.practice_time)."""
    from .models import StudySession
    out = _minutes(since, now or utcnow())
    for uid, m in (db.session.query(StudySession.user_id, func.sum(StudySession.minutes))
                   .filter(StudySession.started_at >= since).group_by(StudySession.user_id)):
        out[uid] = out.get(uid, 0) + int(m or 0)
    return out


def course_minutes(batch, user_ids, now=None):
    """{user_id: practice minutes in this batch's course}: its live lessons she attended, the measured time in its own
    rooms (partner calls, live sessions, the course's events) and its finished challenges."""
    from .journey import _ended
    from .models import Attendance, Challenge, ChallengeEntry, Event, PracticeRoom, Session, VoiceSession
    from .services import PRESENT
    now = now or utcnow()
    out = dict.fromkeys(user_ids, 0)

    def add(uid, m):
        if uid in out:
            out[uid] += m
    for uid, start, mins in (db.session.query(Attendance.user_id, Session.starts_at, Session.duration_minutes)
                             .join(Session, Session.id == Attendance.session_id)
                             .filter(Attendance.status.in_(PRESENT), Session.batch_id == batch.id, Session.starts_at <= now)):
        if _ended(start, mins or 60, now):
            add(uid, mins or 60)
    rooms = {r for r, in db.session.query(PracticeRoom.id).filter(PracticeRoom.batch_id == batch.id)}
    rooms |= {r for r, in db.session.query(Event.room_id).filter(
        Event.program_id == batch.program_id, Event.room_id.isnot(None),
        db.or_(Event.batch_id.is_(None), Event.batch_id == batch.id))}
    if rooms:       # with the small rooms opened from them
        rooms |= {r for r, in db.session.query(PracticeRoom.id).filter(PracticeRoom.parent_id.in_(rooms))}
        for uid, secs in (db.session.query(VoiceSession.user_id, func.sum(VoiceSession.seconds))
                          .filter(VoiceSession.room_id.in_(rooms), VoiceSession.seconds > 0).group_by(VoiceSession.user_id)):
            add(uid, secs / 60)
    for e in (ChallengeEntry.query.join(Challenge, Challenge.id == ChallengeEntry.challenge_id)
              .filter(Challenge.program_id == batch.program_id, ChallengeEntry.status.in_(("done", "reviewed")),
                      ChallengeEntry.done_at.isnot(None))):
        add(e.user_id, e.practice_minutes())
    return {uid: int(m + 1e-6) for uid, m in out.items()}


def castle(me=None, period="month"):
    since = month_bounds()[0] if period == "month" else None
    return board(castle_points(since), me=me)


def course_points(batch, user_ids):
    """{user_id: the points she earned in this batch's course}. The course contest picks its winner by the same
    number (app/contest.py)."""
    from .models import Attendance, Session
    from .points import setting
    from .services import PRESENT
    lessons, tasks, late = _lesson_counts(program_id=batch.program_id)
    challenges = _challenges(program_id=batch.program_id)
    sessions = dict(db.session.query(Attendance.user_id, func.count(Attendance.id))
                    .join(Session, Session.id == Attendance.session_id)
                    .filter(Attendance.status.in_(PRESENT), Session.batch_id == batch.id).group_by(Attendance.user_id).all())
    out = {}
    for uid in user_ids:
        n_late = late.get(uid, 0)
        out[uid] = (5 * sessions.get(uid, 0) + setting("points_lesson") * lessons.get(uid, 0)
                    + setting("points_task") * (tasks.get(uid, 0) - n_late) + setting("points_task_late") * n_late
                    + setting("points_challenge") * challenges.get(uid, 0))
    return out


def course(batch, me=None):
    """The students of one batch, by the points of this course."""
    from .courses.pulse import _students
    return board(course_points(batch, _students(batch)), limit=COURSE_TOP, me=me)


def batches_for(user):
    """The course tabs she may open: her own running batches; the team sees every running one, a trainer her own."""
    from datetime import date
    from .models import Batch, Instructor, Program
    from .my_courses import LIVE_BATCH, tower1
    if user.is_staff or user.has_role("trainer"):
        q = Batch.query.join(Program).filter(Program.tower != 2, Batch.status.in_(LIVE_BATCH),
                                             Batch.start_date <= date.today(), Batch.end_date >= date.today())
        if not user.is_staff:
            q = q.join(Instructor, Instructor.id == Batch.instructor_id).filter(Instructor.user_id == user.id)
        return q.order_by(Batch.start_date, Batch.id).all()
    return [c["batch"] for c in tower1(user)["current"]]
