"""The first mark for weekly summaries (app/courses/summary_score.py): the trainer's page for one task's video text and
key ideas, the follow-up page (a tab per course, then batch, week and state), and the admin's page: who sees the first
mark, whether its services run, how close it is to the trainers."""
from flask import abort, flash, redirect, render_template, request, url_for
from flask_login import current_user

from ..courses import summary_score as ss
from ..decorators import role_required
from ..extensions import db, limiter
from ..forms import ConfirmForm
from ..i18n import translate as t
from ..models import (ADMIN, SUPER_ADMIN, CourseModule, Lesson, LessonProgress, Program, SummaryGuide,
                      SummaryReview)
from .daily_tasks import _mine, _students
from .routes import ALL_STAFF, _can_manage_program, _confirm, _own_batches, bp


@bp.route("/lessons/<int:lesson_id>/summary", methods=["GET", "POST"])
@role_required(*ALL_STAFF)
@limiter.limit("60 per hour", methods=["POST"])
def summary_guide(lesson_id):
    ls = db.get_or_404(Lesson, lesson_id)
    program = ls.module.program
    if not _can_manage_program(program):
        abort(403)
    if not ss.applies(ls):
        abort(404)
    guide = SummaryGuide.query.filter_by(lesson_id=ls.id).first()
    source, ideas = (guide.source or "", guide.ideas or "") if guide else ("", "")
    fresh = False                                    # the ideas on the page are only suggested
    if request.method == "POST":
        _confirm()
        action = request.form.get("action")
        if action == "stop":
            if guide:
                guide.approved = False
                db.session.commit()
            flash(t("ssc.stopped"), "info")
            return redirect(url_for("admin.summary_guide", lesson_id=ls.id))
        if action not in ("suggest", "approve"):
            abort(400)
        source, listed = ss.clean_source(request.form.get("source")), ss.clean_ideas(request.form.get("ideas"))
        ideas = "\n".join(listed)
        if len(source) > ss.MAX_SOURCE:
            flash(t("ssc.source_long", n=ss.MAX_SOURCE), "error")
        elif action == "suggest" and not source:
            flash(t("ssc.need_source"), "error")
        elif action == "approve" and not ss.MIN_IDEAS <= len(listed) <= ss.MAX_IDEAS:
            flash(t("ssc.ideas_count", a=ss.MIN_IDEAS, b=ss.MAX_IDEAS), "error")
        else:
            if guide is None:
                guide = SummaryGuide(lesson_id=ls.id, version=0, approved=False)
                db.session.add(guide)
            guide.source = source or None
            if action == "approve":
                if guide.ideas != ideas:
                    guide.ideas, guide.version = ideas, guide.version + 1
                guide.approved = True
                db.session.commit()
                flash(t("ssc.approved"), "success")
                return redirect(url_for("admin.summary_guide", lesson_id=ls.id))
            db.session.commit()                      # the text is kept whatever the model answers
            try:
                ideas, fresh = "\n".join(ss.suggest_ideas(source)), True
            except ss.NotNow:
                flash(t("ssc.suggest_failed"), "error")
            ls, guide = db.session.get(Lesson, lesson_id), SummaryGuide.query.filter_by(lesson_id=lesson_id).first()
    return render_template("admin/summary_guide.html", ls=ls, program=ls.module.program, guide=guide, source=source,
                           ideas=ideas, fresh=fresh, a=ss.MIN_IDEAS, b=ss.MAX_IDEAS, ai=ss.ai_ready())


# ---------------------------------------------------------------- follow-up: course > batch > week > state
SHOW = ("mark", "missing", "marked")          # waiting for the trainer | not sent | marked


def _tabs():
    """[{"program", "waiting"}] for the courses this user teaches or runs that have summary tasks."""
    has = {pid for (pid,) in db.session.query(CourseModule.program_id).join(Lesson, Lesson.module_id == CourseModule.id)
           .filter(Lesson.slot == ss.SLOT).distinct()}

    def waiting(p):
        return (LessonProgress.query.join(Lesson, Lesson.id == LessonProgress.lesson_id)
                .join(CourseModule, CourseModule.id == Lesson.module_id)
                .filter(CourseModule.program_id == p.id, Lesson.slot == ss.SLOT, LessonProgress.status == "completed",
                        LessonProgress.teacher_score.is_(None), *_mine(p)).count())
    return [{"program": p, "waiting": waiting(p)} for p in Program.query.order_by(Program.sort_order, Program.id)
            if p.id in has and _can_manage_program(p)]


def _state(prog):
    if prog is None or prog.status != "completed":
        return "missing"
    return "mark" if prog.teacher_score is None else "marked"


def _weeks(program, students, everyone):
    """One entry per summary task, newest opened week first and weeks still to come after them:
    {"ls", "guide", "open", "rows": [{"user", "prog", "state", "first"}], "n": {state: count}}.
    everyone = also list members who sent something but have no seat now."""
    lessons = (Lesson.query.join(CourseModule).filter(CourseModule.program_id == program.id, Lesson.slot == ss.SLOT)
               .order_by(Lesson.week_no, Lesson.id).all())
    ids = [ls.id for ls in lessons] or [0]
    guides = {g.lesson_id: g for g in SummaryGuide.query.filter(SummaryGuide.lesson_id.in_(ids))}
    progs = LessonProgress.query.filter(LessonProgress.lesson_id.in_(ids)).all()
    first = ss.for_trainer(progs)
    sent = {}
    for p in progs:
        sent.setdefault(p.lesson_id, {})[p.user_id] = p
    seats, out = {u.id for u in students}, []
    for ls in lessons:
        mine = sent.get(ls.id, {})
        people = list(students) + ([p.user for p in mine.values() if p.user_id not in seats and p.status == "completed"]
                                   if everyone else [])
        rows = [{"user": u, "prog": mine.get(u.id), "state": _state(mine.get(u.id)),
                 "first": first.get(mine[u.id].id) if u.id in mine else None} for u in people]
        rows.sort(key=lambda r: (SHOW.index(r["state"]), (r["user"].full_name or "").lower()))
        out.append({"ls": ls, "guide": guides.get(ls.id), "open": not ls.is_held() and ls.is_released(), "rows": rows,
                    "n": {s: sum(r["state"] == s for r in rows) for s in SHOW}})
    return [w for w in reversed(out) if w["open"]] + [w for w in out if not w["open"]]


@bp.route("/summaries")
@bp.route("/programs/<int:program_id>/summaries")
@role_required(*ALL_STAFF)
def summaries(program_id=None):
    from ..courses.week_plan import plan_batch
    tabs = _tabs()
    if program_id is None:                    # the menu link: the first course with something to mark
        if tabs:
            best = next((x for x in tabs if x["waiting"]), tabs[0])
            return redirect(url_for("admin.summaries", program_id=best["program"].id))
        return render_template("admin/summaries.html", program=None, tabs=[])
    program = db.get_or_404(Program, program_id)
    if not _can_manage_program(program):
        abort(403)
    batches = [] if program.is_free else sorted(_own_batches(program), key=lambda b: b.start_date, reverse=True)
    known = {b.id for b in batches}
    if "batch" in request.args:               # "" = all batches
        batch_id = request.args.get("batch", type=int)
        batch_id = batch_id if batch_id in known else None
    else:                                     # the batch the weekly plan follows now
        now = plan_batch(program)
        batch_id = now.id if now and now.id in known else None
    show = request.args.get("show") if request.args.get("show") in SHOW else None
    weeks = _weeks(program, _students(program, batch_id), everyone=not batch_id and (program.is_free or current_user.is_staff))
    totals = {s: sum(w["n"][s] for w in weeks if w["open"]) for s in SHOW}
    if show:
        weeks = [{**w, "rows": [r for r in w["rows"] if r["state"] == show]} for w in weeks if w["open"] and w["n"][show]]
    # what to mark is open on the page; when nothing waits, the newest week is
    first_open = next((w["ls"].id for w in weeks if w["n"]["mark"]), weeks[0]["ls"].id if weeks else None)
    return render_template("admin/summaries.html", program=program, tabs=tabs, batches=batches, batch_id=batch_id,
                           weeks=weeks, show=show, states=SHOW, totals=totals, first_open=first_open)


@bp.route("/summary-score", methods=["GET", "POST"])
@role_required(SUPER_ADMIN, ADMIN)
def summary_score():
    if request.method == "POST":
        _confirm()
        ss.save_mode(request.form.get("mode"))
        db.session.commit()
        flash(t("flash.saved"), "success")
        return redirect(url_for("admin.summary_score"))
    return render_template("admin/summary_score.html", modes=ss.MODES, mode=ss.mode(), confirm=ConfirmForm(), tabs=_tabs(),
                           voice_up=ss.voice_ready(), ai_up=ss.ai_ready(), cmp=ss.agreement(), close=ss.CLOSE,
                           waiting=SummaryReview.query.filter_by(state="waiting").count())
