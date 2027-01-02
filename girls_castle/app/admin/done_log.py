"""The record of finished tasks of one course (/admin/programs/<id>/done): a table of the students with how much each
has finished, and under it every finished task with its date, mark and what was sent. Filter by batch, student and
period, open one student to see also what she has not done yet, or download it for Excel.

The daily board (daily_tasks.py) answers "who did today's tasks?"; this page answers "what has each one done so far?".
"""
import csv
import io

from flask import Response, abort, redirect, render_template, request, url_for

from .. import done_log as log
from ..cheers import attach
from ..courses.tasks import LOCAL_OFFSET
from ..decorators import role_required
from ..extensions import db
from ..i18n import get_locale, translate as t
from ..models import Program
from .daily_tasks import _students
from .routes import bp, _can_manage_program, _own_batches, ALL_STAFF

PERIODS = (1, 7, 30)      # days; anything else = all the time
PER_PAGE = 50


def _my_programs():
    return [p for p in Program.query.order_by(Program.sort_order, Program.id) if _can_manage_program(p)]


@bp.route("/done-tasks")
@role_required(*ALL_STAFF)
def done_home():
    """The menu link: opens the course whose students finished something most recently (others are one tap away)."""
    from ..models import CourseModule, Lesson, LessonProgress
    programs = _my_programs()
    if not programs:
        return render_template("admin/done_log.html", program=None, programs=[])
    latest = (db.session.query(CourseModule.program_id)
              .join(Lesson, Lesson.module_id == CourseModule.id)
              .join(LessonProgress, LessonProgress.lesson_id == Lesson.id)
              .filter(LessonProgress.status == "completed", LessonProgress.completed_at.isnot(None),
                      CourseModule.program_id.in_([p.id for p in programs]))
              .order_by(LessonProgress.completed_at.desc()).first())
    return redirect(url_for("admin.done_tasks", program_id=latest[0] if latest else programs[0].id))


@bp.route("/programs/<int:program_id>/done")
@role_required(*ALL_STAFF)
def done_tasks(program_id):
    program = db.get_or_404(Program, program_id)
    if not _can_manage_program(program):
        abort(403)
    batch_id = request.args.get("batch", type=int)
    batches = [] if program.is_free else _own_batches(program)
    if not any(b.id == batch_id for b in batches):
        batch_id = None
    days = request.args.get("days", type=int)
    days = days if days in PERIODS else None
    students = _students(program, batch_id)
    member = next((u for u in students if u.id == request.args.get("member", type=int)), None)

    everything = log.entries([u.id for u in students], program)
    table = log.summary(students, everything, log.open_items(program))
    rows = everything
    if member:
        rows = [r for r in rows if r["user"].id == member.id]
    if days:
        start = log.since(days)
        rows = [r for r in rows if r["at"] >= start]
    if request.args.get("format") == "csv":
        return _csv(program, rows)

    pages = max(1, -(-len(rows) // PER_PAGE))
    page = min(max(request.args.get("page", 1, type=int), 1), pages)
    me = next((r for r in table if member and r["user"].id == member.id), None)
    return render_template("admin/done_log.html", program=program, programs=_my_programs(), students=students,
                           table=table, member=member, me=me, why=log.states(member, me["missing"]) if me else {},
                           rows=attach(rows[(page - 1) * PER_PAGE:page * PER_PAGE]), total=len(rows), page=page, pages=pages,
                           batch_id=batch_id, batches=batches, days=days, periods=PERIODS)


def _cell(value):
    """Text members wrote must not run as a formula when the file is opened in Excel."""
    value = "" if value is None else str(value)
    return "'" + value if value[:1] in ("=", "+", "-", "@", "\t", "\r") else value


def _csv(program, rows):
    lang = get_locale()
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow([t(k) for k in ("donelog.col_date", "auth.full_name", "donelog.col_task", "donelog.col_kind", "donelog.col_week",
                               "donelog.csv_score", "donelog.csv_teacher", "donelog.csv_late", "donelog.csv_note")])
    for r in rows:
        w.writerow([(r["at"] + LOCAL_OFFSET).strftime("%Y-%m-%d %H:%M"), _cell(r["user"].full_name),
                    _cell(r["item"].t("title", lang)), t(r["kind"]), r["week"] or "",
                    "" if r["score"] is None else r["score"], "" if r["teacher_score"] is None else r["teacher_score"],
                    t("donelog.yes") if r["late"] else "", _cell(r["feedback"])])
    # BOM so Excel opens Arabic correctly
    return Response("\ufeff" + out.getvalue(), mimetype="text/csv",
                    headers={"Content-Disposition": f"attachment; filename=done-tasks-{program.id}.csv"})
