"""The trainer's presence with each student: her reactions to finished tasks, and the button that opens a chat with her.

Reactions (TaskCheer): a heart, a clap... and / or a short comment on a task the student finished. Written from the
record of finished tasks, the daily board and the student's page (app/admin/cheer_routes.py). The student gets one
notification and sees them on the task's own page, as a small emoji beside the task on the course page (with one line
that sums up the week) and in "What I have done". Not on her profile: Abeer wants it calm. Private: only she and the course
team see them, never the other students.

Chat: a link to the student's own Telegram (the username she gave at sign-up "so your course team can follow up"),
with a greeting already written. Shown only to the admins and to the trainers of her own course.
"""
from datetime import timedelta
from urllib.parse import quote

from flask_login import current_user
from sqlalchemy.orm import joinedload

from .extensions import db
from .i18n import translate as t
from .models import CHEER_KINDS, Batch, ChallengeEntry, Enrollment, Instructor, LessonProgress, Notification, TaskCheer
from .models import PAID_ENROLLMENT
from .models.base import utcnow

NOTE_MAX = 300
RECENT_TASKS = 5


def teaches(user):
    """The signed-in user is an admin, or a trainer of one of this student's batches (confirmed seat). A trainer or an
    admin who takes a course herself is a student there too."""
    if user.id == current_user.id:
        return False
    if current_user.is_staff:
        return user.has_role("member") or has_seat(user)
    if not current_user.has_role("trainer"):
        return False
    return db.session.query(Enrollment.id).join(Batch, Batch.id == Enrollment.batch_id).join(
        Instructor, Instructor.id == Batch.instructor_id).filter(
        Enrollment.user_id == user.id, Enrollment.status.in_(PAID_ENROLLMENT),
        Instructor.user_id == current_user.id).first() is not None


def has_seat(user):
    return Enrollment.query.filter(Enrollment.user_id == user.id, Enrollment.status.in_(PAID_ENROLLMENT)).first() is not None


def may_cheer(target):
    """target: a LessonProgress or ChallengeEntry. The admins and the trainer of her own batch; a free challenge that belongs
    to no course: the trainers of the student's own batch."""
    from .admin.routes import _can_see_work
    if target.user_id == current_user.id:
        return False
    program = target.lesson.module.program if isinstance(target, LessonProgress) else target.challenge.program
    return _can_see_work(program, target.user_id) if program else teaches(target.user)


def finished(target):
    return target.finished if isinstance(target, ChallengeEntry) else target.status == "completed"


def _column(target):
    return TaskCheer.progress_id if isinstance(target, LessonProgress) else TaskCheer.entry_id


def mine(target):
    return TaskCheer.query.filter(_column(target) == target.id, TaskCheer.author_id == current_user.id).first()


def save(target, kind=None, note=None):
    """Set her reaction ("" takes it back) or her comment ("" deletes it); None leaves that part as it is.
    Returns her TaskCheer, or None when nothing is left of it. The caller commits."""
    row = mine(target)
    new = row is None
    if new:
        row = TaskCheer(user_id=target.user_id, author_id=current_user.id)
        setattr(row, _column(target).key, target.id)
    if kind is not None:
        row.kind = kind or None
    if note is not None:
        row.note = note[:NOTE_MAX] or None
    if not row.kind and not row.note:
        if not new:
            db.session.delete(row)
        return None
    if new or note:
        from flask import url_for
        tell_once(target.user_id, "notif.task_cheer", url_for("member.done"), name=current_user.full_name.replace("|", " ")[:120])
    db.session.add(row)
    return row


def tell_once(user_id, key, link, **params):
    """A notification that does not pile up: while the same one is still unread, it only moves back to the top."""
    from .services import notify
    text = "|".join(f"{k}={v}" for k, v in params.items())
    old = Notification.query.filter_by(user_id=user_id, message_key=key, link=link, params=text, is_read=False).first()
    if old:
        old.created_at = utcnow()
    else:
        notify(user_id, key, link, **params)


def forget(progress):
    """The recording these reactions were about is gone (she sends a new one)."""
    TaskCheer.query.filter_by(progress_id=progress.id).delete(synchronize_session=False)


def by_target(progress_ids=(), entry_ids=()):
    """({progress id: [TaskCheer]}, {entry id: [TaskCheer]}), oldest first."""
    out = ({}, {})
    for ids, col, d in ((progress_ids, TaskCheer.progress_id, out[0]), (entry_ids, TaskCheer.entry_id, out[1])):
        ids = list(ids)
        if ids:
            for c in TaskCheer.query.options(joinedload(TaskCheer.author)).filter(col.in_(ids)).order_by(TaskCheer.id):
                d.setdefault(getattr(c, col.key), []).append(c)
    return out


def attach(rows):
    """Add "cheers" to lines of the record of finished tasks (done_log.entries)."""
    p, e = by_target([r["progress"].id for r in rows if r["progress"]], [r["entry"].id for r in rows if r["entry"]])
    for r in rows:
        r["cheers"] = p.get(r["progress"].id, []) if r["progress"] else e.get(r["entry"].id, [])
    return rows


def week_counts(by_task, now=None):
    """One calm line on the course page instead of a list: {emoji: how many} her trainer sent in the last 7 days."""
    start = (now or utcnow()) - timedelta(days=7)
    out = {}
    for c in (c for cheers in by_task.values() for c in cheers):
        if c.updated_at >= start:
            out[c.emoji] = out.get(c.emoji, 0) + 1
    return out


def by_lesson(user, program):
    """{lesson id: [TaskCheer]} for her finished tasks of this course: the marks beside them on the course page."""
    from .models import CourseModule, Lesson
    out = {}
    q = (TaskCheer.query.join(LessonProgress, LessonProgress.id == TaskCheer.progress_id)
         .join(Lesson, Lesson.id == LessonProgress.lesson_id).join(CourseModule, CourseModule.id == Lesson.module_id)
         .options(joinedload(TaskCheer.author), joinedload(TaskCheer.progress))
         .filter(TaskCheer.user_id == user.id, CourseModule.program_id == program.id,
                 LessonProgress.status == "completed").order_by(TaskCheer.id))
    for c in q:
        out.setdefault(c.progress.lesson_id, []).append(c)
    return out


def of(target):
    """The reactions to one finished task or challenge of hers (None = she has not started it)."""
    if target is None or not finished(target):
        return []
    return TaskCheer.query.filter(_column(target) == target.id).order_by(TaskCheer.id).all()


def recent_tasks(user, limit=RECENT_TASKS):
    """For the team's box on her page: her latest finished tasks that this trainer may react to."""
    from .done_log import entries
    out = []
    for r in entries([user.id]):
        if may_cheer(r["progress"] or r["entry"]):
            out.append(r)
            if len(out) == limit:
                break
    return attach(out)


def chat_link(user):
    """Opens her Telegram chat with a greeting ready to edit, or None without a username / phone number.
    https://core.telegram.org/api/links : t.me/<username>?text= and t.me/+<phone>"""
    handle = (user.profile.telegram_username or "").strip().lstrip("@") if user.profile else ""
    if not handle:
        return None
    lang = user.preferred_language if user.preferred_language in ("ar", "en") else None
    text = t("tgchat.hello", lang=lang, name=user.first_name, me=current_user.full_name)
    return f"https://t.me/{quote(handle, safe='+')}?text={quote(text)}"


def register(app):
    app.jinja_env.globals.update(chat_link=chat_link, cheer_kinds=CHEER_KINDS, cheer_note_max=NOTE_MAX)
