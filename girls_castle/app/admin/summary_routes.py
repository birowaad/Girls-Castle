"""The first mark for weekly summaries (app/courses/summary_score.py): the trainer's page for one task's video text and
key ideas, and the admin's page: who sees the first mark, whether its services run, how close it is to the trainers."""
from flask import abort, flash, redirect, render_template, request, url_for

from ..courses import summary_score as ss
from ..decorators import role_required
from ..extensions import db, limiter
from ..forms import ConfirmForm
from ..i18n import translate as t
from ..models import ADMIN, SUPER_ADMIN, Lesson, SummaryGuide, SummaryReview
from .routes import ALL_STAFF, _can_manage_program, _confirm, bp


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


@bp.route("/summary-score", methods=["GET", "POST"])
@role_required(SUPER_ADMIN, ADMIN)
def summary_score():
    if request.method == "POST":
        _confirm()
        ss.save_mode(request.form.get("mode"))
        db.session.commit()
        flash(t("flash.saved"), "success")
        return redirect(url_for("admin.summary_score"))
    return render_template("admin/summary_score.html", modes=ss.MODES, mode=ss.mode(), confirm=ConfirmForm(),
                           voice_up=ss.voice_ready(), ai_up=ss.ai_ready(), cmp=ss.agreement(), close=ss.CLOSE,
                           waiting=SummaryReview.query.filter_by(state="waiting").count())
