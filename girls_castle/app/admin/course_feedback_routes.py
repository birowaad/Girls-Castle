"""Course feedback for the team. A trainer sees only the batches she teaches, an admin sees all of them: every page,
file and single answer goes through _scope() or _require_batch(), never only through what the menu shows.

Only admins decide on testimonials, change the alert limits, write exceptions and download reports."""
from flask import Response, abort, current_app, flash, redirect, render_template, request, url_for
from flask_login import current_user

from ..decorators import role_required
from ..extensions import db
from ..forms import ConfirmForm
from ..i18n import get_locale, translate as t
from ..feedback import reviews, service, stats
from ..feedback.questions import FORMS, from_rows
from ..models import CourseFeedback, CourseFeedbackGrant, CourseReview, GRANT_KINDS, PAID_ENROLLMENT, REVIEW_STATES
from .routes import bp, ALL_STAFF, STAFF, _confirm, _require_batch, _visible_batches


def _scope():
    """The batches this person may see, and the ones left after the page's filters (course, batch, trainer)."""
    mine = [b for b in _visible_batches() if not b.program.is_free and b.status != "cancelled"]
    f = {"program": request.args.get("program", type=int), "batch": request.args.get("batch", type=int),
         "trainer": request.args.get("trainer", type=int) if current_user.is_staff else None}
    if f["batch"]:
        _require_batch(f["batch"])         # 404 / 403 for a batch that is not hers, even with a typed address
    shown = [b for b in mine if (not f["program"] or b.program_id == f["program"]) and (not f["batch"] or b.id == f["batch"])
             and (not f["trainer"] or b.instructor_id == f["trainer"])]
    return mine, shown, f


def _filters(mine, f):
    lang = get_locale()
    return {"f": f, "programs": sorted({(b.program_id, b.program.t("name", lang)) for b in mine}, key=lambda x: x[1]),
            "batches": [b for b in mine if not f["program"] or b.program_id == f["program"]],
            "trainers": sorted({(b.instructor_id, b.instructor.display_name) for b in mine if b.instructor}, key=lambda x: x[1])
            if current_user.is_staff else [], "confirm": ConfirmForm()}


def _numbers(shown):
    """(totals, [{batch, s, alerts}] newest first for batches with students who finished or answers, answers, settings)"""
    cfg = stats.settings()
    rows = service.responses([b.id for b in shown])
    data = {r.id: from_rows(r.answers) for r in rows}
    per = []
    for b in shown:
        answers = [data[r.id] for r in rows if r.batch_id == b.id]
        # someone who sent it stays in the total, even when the limit for "finished" was raised later
        able = service.eligible_ids(b, cfg["min_done"]) | {r.user_id for r in rows if r.batch_id == b.id}
        if able:
            s = stats.summarise(answers, len(able))
            per.append({"batch": b, "s": s, "alerts": stats.alerts(s, cfg)})
    total = stats.summarise(list(data.values()), sum(x["s"]["eligible"] for x in per))
    return total, per, [(r, data[r.id]) for r in rows], cfg


@bp.route("/course-feedback")
@role_required(*ALL_STAFF)
def course_feedback():
    mine, shown, f = _scope()
    total, per, rows, cfg = _numbers(shown)
    texts = {k: [(r, d[k]) for r, d in rows if d.get(k)][:8] for k in ("best", "change", "hard_other", "help_text", "needs_other", "more")}
    ids = [b.id for b in shown] or [0]
    states = dict(db.session.query(CourseReview.status, db.func.count(CourseReview.id))
                  .filter(CourseReview.batch_id.in_(ids)).group_by(CourseReview.status).all())
    return render_template("admin/course_feedback.html", s=total, per=per, texts=texts, cfg=cfg, limits=stats.SETTINGS,
                           review_states=states, **_filters(mine, f))


@bp.route("/course-feedback/settings", methods=["POST"])
@role_required(*STAFF)
def course_feedback_settings():
    _confirm()
    stats.save_settings(request.form)
    db.session.commit()
    flash(t("flash.saved"), "success")
    return redirect(url_for("admin.course_feedback"))


@bp.route("/course-feedback/answers")
@role_required(*ALL_STAFF)
def course_feedback_answers():
    """The single surveys, and for one chosen batch also who has not answered yet and the admin's exceptions."""
    mine, shown, f = _scope()
    q = (request.args.get("q") or "").strip()[:80]
    only = request.args.get("only") if request.args.get("only") in ("unsolved", "unhappy") else None
    rows = [(r, from_rows(r.answers)) for r in service.responses([b.id for b in shown])]
    if only == "unsolved":
        rows = [x for x in rows if x[1].get("help") in ("late", "no")]
    elif only == "unhappy":
        rows = [x for x in rows if x[1].get("nps") is not None and x[1]["nps"] <= 6]
    if q:
        low = q.lower()
        rows = [(r, d) for r, d in rows if low in r.user.full_name.lower()
                or any(low in v.lower() for v in d.values() if isinstance(v, str))]
    roster = None
    if f["batch"] and shown:
        b = shown[0]
        answered = {r.user_id for r in service.responses([b.id])}
        able = service.eligible_ids(b)
        roster = {"batch": b, "grants": CourseFeedbackGrant.query.filter_by(batch_id=b.id).order_by(CourseFeedbackGrant.id.desc()).all(),
                  "students": sorted(((e.user, "sent" if e.user_id in answered else "open" if e.user_id in able else "early")
                                      for e in b.enrollments if e.status in PAID_ENROLLMENT), key=lambda x: (x[1], x[0].full_name))}
    return render_template("admin/course_feedback_answers.html", rows=rows[:200], total=len(rows), q=q, only=only, roster=roster,
                           week_missing=len(service.week_missing(shown[0])) if roster else 0,
                           **_filters(mine, f))


@bp.route("/course-feedback/answers/<int:feedback_id>")
@role_required(*ALL_STAFF)
def course_feedback_one(feedback_id):
    row = db.get_or_404(CourseFeedback, feedback_id)
    _require_batch(row.batch_id)
    if row.status != "submitted":        # an unsent draft is hers alone
        abort(404)
    sections, _, numbers = FORMS[row.form]
    nth = sum(r.attempt <= row.attempt for r in service.sent(row.user_id, row.batch_id, row.form))
    return render_template("admin/course_feedback_one.html", row=row, data=from_rows(row.answers), sections=sections, numbers=numbers, nth=nth)


@bp.route("/course-feedback/batches/<int:batch_id>/exception", methods=["POST"])
@role_required(*STAFF)
def course_feedback_grant(batch_id):
    """Let one student send the survey before she finished the course, or send it once more. The reason is kept."""
    _confirm()
    batch = _require_batch(batch_id)
    user_id, kind = request.form.get("user_id", type=int), request.form.get("kind")
    reason = (request.form.get("reason") or "").strip()[:300]
    back = redirect(url_for("admin.course_feedback_answers", batch=batch.id) + "#students")
    if kind not in GRANT_KINDS or batch.program.is_free or not any(
            e.user_id == user_id and e.status in PAID_ENROLLMENT for e in batch.enrollments):
        abort(400)
    if len(reason) < 5:
        flash(t("cfb.grant_reason"), "error")
        return back
    sent = len(service.sent(user_id, batch.id))
    given = CourseFeedbackGrant.query.filter_by(batch_id=batch.id, user_id=user_id, kind=kind).count()
    if (kind == "again" and (not sent or given >= sent)) or (kind == "early" and user_id in service.eligible_ids(batch)):
        flash(t("cfb.grant_useless"), "info")
        return back
    db.session.add(CourseFeedbackGrant(user_id=user_id, batch_id=batch.id, kind=kind, reason=reason, granted_by_id=current_user.id))
    db.session.commit()
    current_app.logger.info("COURSE FEEDBACK exception (%s): user %s, batch %s, by %s", kind, user_id, batch.id, current_user.id)
    flash(t("cfb.grant_done"), "success")
    return back


@bp.route("/course-feedback/batches/<int:batch_id>/open", methods=["POST"])
@role_required(*STAFF)
def course_feedback_open(batch_id):
    """Open the short survey about the platform for a whole running batch. The reason is kept for each student."""
    _confirm()
    batch = _require_batch(batch_id)
    reason = (request.form.get("reason") or "").strip()[:300]
    back = redirect(url_for("admin.course_feedback_week", batch=batch.id))
    if not service.running(batch):
        abort(400)
    if len(reason) < 5:
        flash(t("cfb.grant_reason"), "error")
        return back
    n = service.open_week(batch, reason, current_user.id)
    db.session.commit()
    current_app.logger.info("COURSE FEEDBACK week survey opened: batch %s, %s students, by %s", batch.id, n, current_user.id)
    flash(t("cfb.open_done", n=n) if n else t("cfb.open_none"), "success" if n else "info")
    return back


@bp.route("/course-feedback/platform")
@role_required(*ALL_STAFF)
def course_feedback_week():
    """The short survey about the platform: totals, and by name only the students who are stuck and need the team."""
    mine, shown, f = _scope()
    rows = [(r, from_rows(r.answers)) for r in service.responses([b.id for b in shown], "week")]
    open_for = {(g.user_id, g.batch_id) for g in CourseFeedbackGrant.query.filter(
        CourseFeedbackGrant.kind == "week", CourseFeedbackGrant.batch_id.in_([b.id for b in shown] or [0]))}
    return render_template("admin/course_feedback_week.html", s=stats.summarise_week([d for _, d in rows], len(open_for)), rows=rows[:60],
                           stuck=[(r, d) for r, d in rows if d.get("w_contact") == "yes" or d.get("w_helped") == "no"], cfg=stats.settings(),
                           shown=shown, week_missing=len(service.week_missing(shown[0])) if f["batch"] and shown else 0, **_filters(mine, f))


@bp.route("/course-feedback/report.<fmt>")
@role_required(*STAFF)
def course_feedback_report(fmt):
    """Totals only, to be shared: no names, no single answers, and no numbers of a batch with very few answers."""
    from ..feedback import export
    if fmt not in ("xlsx", "pdf"):
        abort(404)
    _, shown, f = _scope()
    total, per, _, cfg = _numbers(shown)
    body = (export.xlsx if fmt == "xlsx" else export.pdf)(total, per, cfg)
    mime = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet" if fmt == "xlsx" else "application/pdf"
    return Response(body, mimetype=mime, headers={"Content-Disposition": f"attachment; filename=course-feedback.{fmt}",
                                                  "Cache-Control": "no-store"})


# ---------------- testimonials ----------------
@bp.route("/course-reviews")
@role_required(*ALL_STAFF)
def course_reviews():
    mine, shown, f = _scope()
    status = request.args.get("status") if request.args.get("status") in REVIEW_STATES else None
    q = (request.args.get("q") or "").strip()[:80]
    rows = (CourseReview.query.filter(CourseReview.batch_id.in_([b.id for b in shown] or [0]))
            .order_by(CourseReview.updated_at.desc()).all())
    counts = {s: sum(r.status == s for r in rows) for s in REVIEW_STATES}
    if status:
        rows = [r for r in rows if r.status == status]
    if q:
        rows = [r for r in rows if q.lower() in f"{r.user.full_name} {r.body} {r.excerpt or ''}".lower()]
    rows = rows[:100]
    return render_template("admin/course_reviews.html", rows=rows, status=status, q=q, counts=counts, states=REVIEW_STATES,
                           checked={r.id: reviews.verified(r) for r in rows}, body_max=reviews.BODY_MAX, **_filters(mine, f))


def _review(review_id):
    _confirm()
    return db.get_or_404(CourseReview, review_id)


@bp.route("/course-reviews/<int:review_id>/<any(approve, reject, hide, archive):action>", methods=["POST"])
@role_required(*STAFF)
def course_review_decide(review_id, action):
    return _do(_review(review_id), lambda r: reviews.decide(r, action, current_user, request.form.get("note")))


@bp.route("/course-reviews/<int:review_id>/excerpt", methods=["POST"])
@role_required(*STAFF)
def course_review_excerpt(review_id):
    return _do(_review(review_id), lambda r: reviews.edit_excerpt(r, request.form.get("excerpt"), current_user, request.form.get("note")))


def _do(review, change):
    try:
        change(review)
        db.session.commit()
        flash(t("flash.saved"), "success")
    except reviews.Refused as exc:
        db.session.rollback()
        flash(t(str(exc)), "error")
    return redirect(url_for("admin.course_reviews", status=request.args.get("status") or None) + f"#r{review.id}")
