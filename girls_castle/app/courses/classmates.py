"""Classmates' progress on the course page: members who chose to show theirs, so they cheer each other on.

Off until she turns it on herself (MemberProfile.show_progress; on the course page, "What I have done" and her
profile), and she can hide it again at any time: she disappears from the list at once.
Seen only by the students of the same batch (free courses: the members who joined the course) and the course team.
What shows: first name, picture, finished tasks out of the open ones and the overall course number. Never her
recordings, answers, marks, late tasks or the names of tasks she has not done. No places, and someone who shows her
progress but has finished nothing yet is not listed to the others.
"""
from ..extensions import db
from ..tower2 import first_name
from .progress import _batch, daily, overall


def can_share(user):
    """Only students choose this; trainers and admins have no progress to show."""
    return bool(user.profile and user.has_role("member"))


def _sharing(program, batch):
    """Active students of this batch (or of this free course) who show their progress."""
    from ..models import CourseJoin, Enrollment, MemberProfile, PAID_ENROLLMENT, User
    q = User.query.join(MemberProfile, MemberProfile.user_id == User.id).filter(MemberProfile.show_progress.is_(True))
    if program.is_free:
        q = q.join(CourseJoin, CourseJoin.user_id == User.id).filter(CourseJoin.program_id == program.id)
    elif batch:
        q = q.join(Enrollment, Enrollment.user_id == User.id).filter(
            Enrollment.batch_id == batch.id, Enrollment.status.in_(PAID_ENROLLMENT))
    else:
        return []
    return [u for u in q if u.is_active and u.has_role("member")]


def classmates(viewer, program, now=None):
    """{"can_share", "sharing", "rows": [{"user", "name", "me", "done", "total", "pct", "today"}]}, most done first.
    "today" is True when she has finished all of today's tasks."""
    from ..models import LessonProgress
    batch = None if program.is_free else _batch(viewer.id, program)
    users = _sharing(program, batch)
    lesson_ids = [ls.id for m in program.modules for ls in m.lessons]
    status = {u.id: {} for u in users}
    if users and lesson_ids:
        for uid, lid, st in db.session.query(LessonProgress.user_id, LessonProgress.lesson_id, LessonProgress.status).filter(
                LessonProgress.user_id.in_(list(status)), LessonProgress.lesson_id.in_(lesson_ids)):
            status[uid][lid] = st
    rows = []
    for u in users:
        if "completed" not in status[u.id].values():
            continue
        whole, day = overall(u.id, program, status[u.id], now, batch=batch), daily(program, status[u.id], now)
        if whole["done"]:
            rows.append({"user": u, "name": first_name(u), "me": u.id == viewer.id, "done": whole["done"],
                         "total": whole["total"], "pct": whole["pct"],
                         "today": bool(day and day["today"]["total"] and day["today"]["done"] == day["today"]["total"])})
    rows.sort(key=lambda r: (-r["done"], r["name"]))
    return {"can_share": can_share(viewer), "sharing": bool(can_share(viewer) and viewer.profile.show_progress),
            "rows": rows}
