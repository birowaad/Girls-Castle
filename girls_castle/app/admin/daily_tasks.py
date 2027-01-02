"""The trainer's daily board for one course: which students finished the tasks that opened on a given day.

For the chosen day (Riyadh day, like the course page's "today's tasks"): every lesson that opened that day, and for
each student whose seat is confirmed, whether she finished it, her score on auto-checked questions and her written
answer. Under it, students who have not finished anything in the last few days although lessons were open, so the
trainer can reach out early. Works for every course (the Speaking course first of all).
"""
from datetime import date, datetime, timedelta

from flask import render_template, request, abort

from ..decorators import role_required
from ..extensions import db
from ..models import Program, Batch, Enrollment, Lesson, CourseModule, LessonProgress, PAID_ENROLLMENT
from ..models.base import utcnow
from ..courses.tasks import LOCAL_OFFSET, local_day, pass_mark
from .routes import bp, _can_manage_program, _can_see_work, _own_batches, _own_students, ALL_STAFF

QUIET_DAYS = 3


def _students(program, batch_id=None):
    """The course's students that the signed-in user may see: a trainer's own batches, or all of them for admins."""
    if program.is_free:      # Tower 2: the members who pressed "Start this course" (app/my_courses.py)
        from ..my_courses import joined_users
        return sorted(joined_users(program), key=lambda u: (u.full_name or "").lower())
    q = (Enrollment.query.join(Batch).filter(Batch.program_id == program.id, Enrollment.status.in_(PAID_ENROLLMENT)))
    q = q.filter(Batch.id.in_([b.id for b in _own_batches(program) if not batch_id or b.id == batch_id] or [0]))
    seen = {}
    for e in q:
        seen.setdefault(e.user_id, e.user)
    return sorted(seen.values(), key=lambda u: (u.full_name or "").lower())


def _day_lessons(program, day):
    """Lessons of the course that opened on this local day, in course order."""
    start = datetime.combine(day, datetime.min.time()) - LOCAL_OFFSET
    end = start + timedelta(days=1)
    rows = (Lesson.query.join(CourseModule).filter(CourseModule.program_id == program.id,
                                                   Lesson.publish_at >= start, Lesson.publish_at < end)
            .order_by(CourseModule.position, Lesson.position, Lesson.id).all())
    return [ls for ls in rows if not ls.is_held()]


def daily_board(program, day, batch_id=None, now=None):
    now = now or utcnow()
    students = _students(program, batch_id)
    lessons = _day_lessons(program, day)
    ids = [ls.id for ls in lessons] or [0]
    uids = [u.id for u in students] or [0]
    grid = {(r.user_id, r.lesson_id): r for r in
            LessonProgress.query.filter(LessonProgress.lesson_id.in_(ids), LessonProgress.user_id.in_(uids))}
    rows = []
    for u in students:
        done = sum(1 for ls in lessons if (g := grid.get((u.id, ls.id))) and g.status == "completed")
        scores = [g.score for ls in lessons if (g := grid.get((u.id, ls.id))) and g.score is not None]
        rows.append({"user": u, "done": done, "all": bool(lessons) and done == len(lessons),
                     "avg": round(sum(scores) / len(scores)) if scores else None})
    rows.sort(key=lambda r: (-r["done"], (r["user"].full_name or "").lower()))
    per_lesson = {ls.id: sum(1 for u in students if (g := grid.get((u.id, ls.id))) and g.status == "completed")
                  for ls in lessons}
    from ..cheers import by_target
    done_ids = [g.id for g in grid.values() if g.status == "completed"]
    return {"day": day, "lessons": lessons, "rows": rows, "cheers": by_target(done_ids)[0], "grid": grid, "per_lesson": per_lesson,
            "finished_all": sum(1 for r in rows if r["all"]), "students": len(students),
            "quiet": _quiet(program, students, now), "pass": {ls.id: pass_mark(ls) for ls in lessons}}


def _quiet(program, students, now):
    """Students with open lessons but nothing finished in the last QUIET_DAYS days: [(user, last_done or None)]."""
    since = now - timedelta(days=QUIET_DAYS)
    opened = (Lesson.query.join(CourseModule).filter(CourseModule.program_id == program.id,
                                                     (Lesson.publish_at.is_(None)) | (Lesson.publish_at <= now)).all())
    if not opened or not students:
        return []
    ids = [ls.id for ls in opened]
    out = []
    for u in students:
        last = (db.session.query(db.func.max(LessonProgress.completed_at))
                .filter(LessonProgress.user_id == u.id, LessonProgress.lesson_id.in_(ids),
                        LessonProgress.status == "completed").scalar())
        done_n = (LessonProgress.query.filter(LessonProgress.user_id == u.id, LessonProgress.lesson_id.in_(ids),
                                              LessonProgress.status == "completed").count())
        if done_n < len(ids) and (last is None or last < since):
            out.append((u, last))
    return out


@bp.route("/programs/<int:program_id>/daily")
@role_required(*ALL_STAFF)
def daily_tasks(program_id):
    program = db.get_or_404(Program, program_id)
    if not _can_manage_program(program):
        abort(403)
    try:
        day = date.fromisoformat(request.args.get("day", ""))
    except ValueError:
        day = local_day(utcnow())
    batch_id = request.args.get("batch", type=int)
    batches = _own_batches(program)
    if batch_id and not any(b.id == batch_id for b in batches):
        batch_id = None
    board = daily_board(program, day, batch_id)
    return render_template("admin/daily_tasks.html", program=program, b=board, batch_id=batch_id, batches=batches,
                           prev_day=day - timedelta(days=1), next_day=day + timedelta(days=1),
                           today=local_day(utcnow()), to_grade_n=len(to_grade(program)))


# ---------------------------------------------------------------- tasks the trainer marks herself
def _mine(program):
    """Query filter: only the work of the students this user may see."""
    own = _own_students(program)
    return [] if own is None else [LessonProgress.user_id.in_(own or [0])]


def to_grade(program):
    """Sent-in tasks of this course that wait for this trainer's mark (Lesson.review_mode == "teacher"), oldest first."""
    return (LessonProgress.query.join(Lesson, Lesson.id == LessonProgress.lesson_id)
            .join(CourseModule, CourseModule.id == Lesson.module_id)
            .filter(CourseModule.program_id == program.id, Lesson.review_mode == "teacher",
                    LessonProgress.status == "completed", LessonProgress.teacher_score.is_(None), *_mine(program))
            .order_by(LessonProgress.completed_at).all())


def by_task(pending):
    """[(lesson, [progress])] in course order, so a week's recordings are marked together."""
    groups = {}
    for g in pending:
        groups.setdefault(g.lesson, []).append(g)
    return sorted(groups.items(), key=lambda x: (x[0].week_no or 0, x[0].module.position, x[0].position, x[0].id))


def _graded(program, limit=20, lesson_id=None):
    return (LessonProgress.query.join(Lesson, Lesson.id == LessonProgress.lesson_id)
            .join(CourseModule, CourseModule.id == Lesson.module_id)
            .filter(CourseModule.program_id == program.id, LessonProgress.teacher_score.isnot(None), *_mine(program))
            .filter(*([Lesson.id == lesson_id] if lesson_id else []))
            .order_by(LessonProgress.graded_at.desc()).limit(limit).all())


@bp.route("/programs/<int:program_id>/grading", methods=["GET", "POST"])
@role_required(*ALL_STAFF)
def grading(program_id):
    """Presentations and corrections: the trainer listens to what each student sent and gives a mark (0-100) and a
    short note. The student counted the task for her day when she sent it; the mark is added to it and she is told."""
    from flask import redirect, url_for, flash
    from flask_login import current_user
    from ..i18n import translate as t
    from ..services import notify
    from .routes import _confirm
    program = db.get_or_404(Program, program_id)
    if not _can_manage_program(program):
        abort(403)
    only = db.session.get(Lesson, request.args.get("lesson", type=int) or 0)       # one task of the course, or all
    only = only if only and only.module.program_id == program.id else None
    here = url_for("admin.grading", program_id=program.id, lesson=only.id if only else None)
    if request.method == "POST":
        _confirm()
        prog = (LessonProgress.query.filter_by(id=request.form.get("progress_id", type=int))
                .with_for_update().first_or_404())
        if prog.lesson.module.program_id != program.id:
            abort(404)
        if not _can_see_work(program, prog.user_id):
            abort(403)
        if prog.lesson.records and prog.status != "completed":   # she deleted it while this page was open
            flash(t("grade.withdrawn", name=prog.user.first_name), "info")
            return redirect(here)
        score = request.form.get("score", type=int)
        if score is None or not 0 <= score <= 100:
            flash(t("grade.bad_score"), "error")
            return redirect(here + f"#p{prog.id}")
        first = prog.teacher_score is None
        prog.teacher_score = score
        prog.teacher_feedback = (request.form.get("feedback") or "").strip()[:2000] or None
        prog.graded_at, prog.graded_by_id = utcnow(), current_user.id
        if first:
            notify(prog.user_id, "notif.task_graded", url_for("courses.lesson", lesson_id=prog.lesson_id),
                   title=prog.lesson.title_en, title_ar=prog.lesson.title_ar)
        db.session.commit()
        flash(t("grade.saved", name=prog.user.first_name, score=score), "success")
        return redirect(here)
    from ..courses import summary_score
    everything = to_grade(program)
    pending = [g for g in everything if only is None or g.lesson_id == only.id]
    graded = _graded(program, 100 if only else 20, only.id if only else None)
    return render_template("admin/grading.html", program=program, pending=pending, graded=graded, only=only, n_all=len(everything),
                           tasks=by_task(everything), groups=by_task(pending),
                           first_marks=summary_score.for_trainer(pending + graded),
                           edit_id=request.args.get("edit", type=int))
