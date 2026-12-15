from flask import Blueprint, render_template, request, redirect, url_for, flash, abort, jsonify
from flask_login import login_required, current_user

from ..decorators import member_access_required
from ..extensions import db
from ..forms import ConfirmForm
from ..i18n import translate as t
from ..models import Program, Lesson, LessonProgress, Enrollment, Batch, ProgressRecord
from ..models.base import utcnow
from ..services import check_achievements, course_certificate, issue_course_certificate, notify

bp = Blueprint("courses", __name__)


def can_view_course(program):
    if current_user.is_staff or current_user.has_role("trainer"):
        return True
    return (Enrollment.query.join(Batch)
            .filter(Enrollment.user_id == current_user.id, Batch.program_id == program.id,
                    Enrollment.status.in_(("pending", "active", "completed"))).first() is not None)


def visible_lessons(module):
    if current_user.is_authenticated and (current_user.is_staff or current_user.has_role("trainer")):
        return list(module.lessons)
    return [ls for ls in module.lessons if ls.is_released()]


def course_progress(user_id, program):
    lessons = [ls for m in program.modules for ls in m.lessons if ls.is_released()]
    if not lessons:
        return {"done": 0, "total": 0, "pct": 0, "status": {}}
    rows = LessonProgress.query.filter(LessonProgress.user_id == user_id,
                                       LessonProgress.lesson_id.in_([ls.id for ls in lessons])).all()
    status = {r.lesson_id: r.status for r in rows}
    done = sum(1 for s in status.values() if s == "completed")
    return {"done": done, "total": len(lessons), "pct": round(done / len(lessons) * 100), "status": status}


@bp.route("/<slug>")
@member_access_required
def course(slug):
    program = Program.query.filter_by(slug=slug).first_or_404()
    if not can_view_course(program):
        flash(t("course.enroll_first"), "info")
        return redirect(url_for("programs.detail", slug=slug))
    return render_template("courses/course.html", program=program, p=course_progress(current_user.id, program),
                           visible=visible_lessons)


@bp.route("/lesson/<int:lesson_id>")
@member_access_required
def lesson(lesson_id):
    ls = db.get_or_404(Lesson, lesson_id)
    program = ls.module.program
    if not can_view_course(program):
        abort(403)
    if not ls.is_released() and not (current_user.is_staff or current_user.has_role("trainer")):
        abort(404)
    prog = LessonProgress.query.filter_by(user_id=current_user.id, lesson_id=ls.id).first()
    flat = [x for m in program.modules for x in visible_lessons(m)]
    idx = flat.index(ls)
    nxt = flat[idx + 1] if idx + 1 < len(flat) else None
    prv = flat[idx - 1] if idx > 0 else None
    return render_template("courses/lesson.html", ls=ls, program=program, prog=prog, nxt=nxt, prv=prv,
                           p=course_progress(current_user.id, program), confirm=ConfirmForm())


def _save_progress(ls, status, seconds=0, submission=None):
    prog = LessonProgress.query.filter_by(user_id=current_user.id, lesson_id=ls.id).first()
    if not prog:
        prog = LessonProgress(user_id=current_user.id, lesson_id=ls.id, status="started")
        db.session.add(prog)
    prog.watched_seconds = max(prog.watched_seconds or 0, int(seconds or 0))
    if submission is not None:
        prog.submission = submission
    if status == "completed" and prog.status != "completed":
        prog.status, prog.completed_at = "completed", utcnow()
        db.session.add(ProgressRecord(user_id=current_user.id, kind="activity", note=f"Lesson: {ls.title_en}"))
        db.session.flush()
        check_achievements(current_user)
        db.session.commit()
        program = ls.module.program
        p = course_progress(current_user.id, program)
        if p["total"] and p["done"] >= p["total"] and not course_certificate(current_user, program):
            notify(current_user.id, "notif.certificate_ready", url_for("courses.certificate", slug=program.slug),
                   program=program.name_en, program_ar=program.name_ar)
    db.session.commit()
    return prog


@bp.route("/lesson/<int:lesson_id>/progress", methods=["POST"])
@member_access_required
def progress(lesson_id):
    """Called by the video player (started / completed) and by the 'mark as done' button."""
    ls = db.get_or_404(Lesson, lesson_id)
    if not can_view_course(ls.module.program):
        abort(403)
    data = request.get_json(silent=True) or request.form
    status = data.get("status")
    if status not in ("started", "completed"):
        abort(400)
    if status == "completed" and ls.kind == "task":
        abort(400)  # tasks are completed by submitting work
    prog = _save_progress(ls, status, data.get("seconds", 0))
    if request.is_json:
        return jsonify({"status": prog.status})
    return redirect(url_for("courses.lesson", lesson_id=ls.id))


@bp.route("/lesson/<int:lesson_id>/submit", methods=["POST"])
@member_access_required
def submit(lesson_id):
    ls = db.get_or_404(Lesson, lesson_id)
    if not can_view_course(ls.module.program) or not ConfirmForm().validate_on_submit():
        abort(403)
    text = (request.form.get("submission") or "").strip()[:5000]
    if len(text) < 2:
        flash(t("v.required"), "error")
    else:
        _save_progress(ls, "completed", submission=text)
        flash(t("course.submitted"), "success")
    return redirect(url_for("courses.lesson", lesson_id=ls.id))



@bp.route("/<slug>/certificate", methods=["GET", "POST"])
@login_required
def certificate(slug):
    """Claim the certificate once every released lesson of the course is completed."""
    program = Program.query.filter_by(slug=slug).first_or_404()
    if not can_view_course(program):
        abort(403)
    existing = course_certificate(current_user, program)
    if existing:
        return redirect(url_for("main.verify_certificate", code=existing.code))
    p = course_progress(current_user.id, program)
    if not p["total"] or p["done"] < p["total"]:
        flash(t("cert.not_yet", done=p["done"], total=p["total"]), "info")
        return redirect(url_for("courses.course", slug=slug))
    form = ConfirmForm()
    if request.method == "POST":
        if not form.validate_on_submit():
            abort(400)
        name = " ".join((request.form.get("name") or "").split())[:90]
        if len(name) < 3:
            flash(t("cert.name_needed"), "error")
            return redirect(request.url)
        cert = issue_course_certificate(current_user, program, name=name, lessons_done=p["done"])
        db.session.commit()
        flash(t("cert.congrats"), "success")
        return redirect(url_for("main.verify_certificate", code=cert.code))
    return render_template("courses/claim_certificate.html", program=program, p=p, confirm=form,
                           default_name=current_user.full_name.replace("(sample)", "").strip())
