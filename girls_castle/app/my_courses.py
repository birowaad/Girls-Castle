"""Her own courses: a member sees only the courses she is enrolled in, never the whole list of open courses.

Tower 1 (paid)
    current   her confirmed seat ("active") in a batch that has not ended (upcoming, open or running, end date not
              passed). The course, its daily tasks and its trainer are here.
    waiting   a seat she asked for and the team has not confirmed yet ("pending"): a card without the content.
    previous  a finished seat ("completed"), or a confirmed seat whose batch has ended: listed apart, with the
              certificate.
    A member with a current or waiting seat sees only her own courses ("My courses", /courses/mine). The list of open
    courses (/programs/) is for a member who has no course yet, so she can choose one. Staff and trainers see all.

Tower 2 (free)
    A free course has no seat or payment: she presses "Start this course" (CourseJoin). Once she has started one, the
    learning center shows only the free courses she started; before that it shows all of them so she can choose. If
    she leaves a free course it disappears from her list, and the choice comes back once she has none.
"""
from datetime import date

from .extensions import db

LIVE_BATCH = ("upcoming", "open", "running")


def sees_everything(user):
    return bool(user and getattr(user, "is_authenticated", False) and (user.is_staff or user.has_role("trainer")))


def tower1(user, today=None):
    """{"current": [...], "waiting": [...], "previous": [...]} of her Tower 1 seats; each item has e, program, batch,
    progress (lessons done, only for a confirmed seat whose course has lessons)."""
    from .courses.routes import course_progress
    today = today or date.today()
    out = {"current": [], "waiting": [], "previous": []}
    if user is None or not getattr(user, "is_authenticated", False):
        return out
    for e in user.enrollments:
        b = e.batch
        p = b.program
        if p.is_free or e.status == "withdrawn":
            continue
        live = b.status in LIVE_BATCH and b.end_date >= today
        if e.status == "pending":
            if live:
                out["waiting"].append(e)
            continue
        if e.status == "active" and live:
            out["current"].append(e)
        else:
            out["previous"].append(e)

    def card(e):
        p = e.batch.program
        return {"e": e, "program": p, "batch": e.batch, "paid": e.paid,
                "progress": course_progress(user.id, p) if e.paid and p.modules else None}
    for k in out:
        out[k] = sorted((card(e) for e in out[k]), key=lambda c: c["batch"].start_date, reverse=(k == "previous"))
    return out


def has_tower1_course(user):
    mine = tower1(user)
    return bool(mine["current"] or mine["waiting"])


def owns_program(user, program):
    """She has a seat (any status but withdrawn) in this Tower 1 course."""
    return any(e.status != "withdrawn" and e.batch.program_id == program.id for e in user.enrollments)


# ------------------------------------------------------------------ Tower 2
def joined_ids(user):
    from .models import CourseJoin
    if user is None or not getattr(user, "is_authenticated", False):
        return set()
    return {j.program_id for j in CourseJoin.query.filter_by(user_id=user.id)}


def has_joined(user, program):
    from .models import CourseJoin
    return CourseJoin.query.filter_by(user_id=user.id, program_id=program.id).first() is not None


def join(user, program):
    """Add this free course to her list. Returns True when it was new."""
    from .models import CourseJoin
    if not program.is_free or has_joined(user, program):
        return False
    db.session.add(CourseJoin(user_id=user.id, program_id=program.id))
    db.session.commit()
    return True


def leave(user, program):
    from .models import CourseJoin
    n = CourseJoin.query.filter_by(user_id=user.id, program_id=program.id).delete()
    db.session.commit()
    return bool(n)


def joined_users(program):
    from .models import CourseJoin
    return [j.user for j in CourseJoin.query.filter_by(program_id=program.id) if j.user]
