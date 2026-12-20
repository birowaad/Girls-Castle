from flask import Blueprint, render_template, request, redirect, url_for, flash, abort, jsonify, current_app
from flask_login import login_required, current_user

from ..decorators import member_access_required
from ..extensions import db, limiter
from ..forms import ConfirmForm
from ..i18n import translate as t
from ..models import Program, Lesson, LessonProgress, Enrollment, Batch, ProgressRecord, LessonFile, PAID_ENROLLMENT
from ..models.base import utcnow
from datetime import timedelta
from ..services import check_achievements, course_certificate, issue_course_certificate, notify

bp = Blueprint("courses", __name__)


def can_view_course(program):
    """Tower 1 is paid: the course opens only once her payment is confirmed (seat "active" or "completed").
    Tower 2 courses (Program.tower == 2) are free and open to every member."""
    if program.is_free:
        return True
    if current_user.is_staff or current_user.has_role("trainer"):
        return True
    return (Enrollment.query.join(Batch)
            .filter(Enrollment.user_id == current_user.id, Batch.program_id == program.id,
                    Enrollment.status.in_(PAID_ENROLLMENT)).first() is not None)


def awaiting_payment(program):
    """She asked for a seat in this course and the team has not confirmed her payment yet."""
    return (Enrollment.query.join(Batch)
            .filter(Enrollment.user_id == current_user.id, Batch.program_id == program.id,
                    Enrollment.status == "pending").first() is not None)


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
        flash(t("course.awaiting_payment") if awaiting_payment(program) else t("course.enroll_first"), "info")
        return redirect(url_for("programs.detail", slug=slug))
    from .tasks import todays_tasks, achievement
    p = course_progress(current_user.id, program)
    released = [ls for m in program.modules for ls in m.lessons if ls.is_released()]
    return render_template("courses/course.html", program=program, p=p, visible=visible_lessons,
                           today=todays_tasks(released, p["status"]), ach=achievement(current_user.id, program, p),
                           **_together(program))


def _together(program, lesson=None):
    """Tower 2: the free 25-minute group sessions for this course (or lesson), for "study with classmates"."""
    if not program.is_free:
        return {"together": None}
    from ..tower2_courses import upcoming_sessions, SESSION_MINUTES
    from ..events.timing import member_offset, to_local
    off = member_offset()
    rows = [{"ev": ev, "local": to_local(ev.starts_at, off),
             "going": any(r.user_id == current_user.id for r in ev.rsvps)}
            for ev in upcoming_sessions(program, lesson=lesson)]
    return {"together": {"rows": rows, "minutes": SESSION_MINUTES,
                         "min_start": to_local(utcnow(), off).strftime("%Y-%m-%dT%H:%M")}}


@bp.route("/<slug>/session", methods=["POST"])
@member_access_required
@limiter.limit("6 per hour")
def propose_session(slug):
    """A member proposes a free 25-minute group session about a Tower 2 course (or one of its lessons)."""
    from ..tower2_courses import create_session, local_to_utc
    from ..events.timing import parse_offset, member_offset
    program = Program.query.filter_by(slug=slug).first_or_404()
    if not program.is_free or not ConfirmForm().validate_on_submit():
        abort(403)
    lesson = None
    lid = request.form.get("lesson_id", type=int)
    if lid:
        lesson = db.session.get(Lesson, lid)
        if lesson is None or lesson.module.program_id != program.id or not lesson.is_released():
            abort(404)
    off = parse_offset(request.form.get("tzo"))
    off = member_offset() if off is None else off
    starts = local_to_utc(request.form.get("starts_at"), off)
    back = url_for("courses.lesson", lesson_id=lesson.id) if lesson else url_for("courses.course", slug=slug)
    if not starts or starts < utcnow() - timedelta(minutes=5) or starts > utcnow() + timedelta(days=60):
        flash(t("events.invalid"), "error")
        return redirect(back + "#together")
    ev = create_session(current_user, program, starts, lesson=lesson)
    db.session.commit()
    flash(t("t2c.session_made"), "success")
    return redirect(url_for("events.detail", event_id=ev.id, added=1) + "#add-calendar")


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
    from .tasks import lesson_questions, saved_answers, grade, pass_mark
    questions = lesson_questions(ls)
    mine = saved_answers(prog) if prog else {}
    checked = grade(questions, mine) if questions and prog and prog.attempts and prog.answers else None
    lesson_done = request.args.get("done") == "1" and prog is not None and prog.status == "completed"
    return render_template("courses/lesson.html", ls=ls, program=program, prog=prog, nxt=nxt, prv=prv,
                           p=course_progress(current_user.id, program), confirm=ConfirmForm(),
                           questions=questions, mine=mine, checked=checked, need=pass_mark(ls),
                           lesson_done=lesson_done, lesson_points=_lesson_points(ls), **_together(program, ls))


def _save_progress(ls, status, seconds=0, submission=None):
    prog = LessonProgress.query.filter_by(user_id=current_user.id, lesson_id=ls.id).first()
    if not prog:
        prog = LessonProgress(user_id=current_user.id, lesson_id=ls.id, status="started")
        db.session.add(prog)
    prog.watched_seconds = max(prog.watched_seconds or 0, int(seconds or 0))
    if submission is not None:
        prog.submission = submission
    prog.just_done = False
    if status == "completed" and prog.status != "completed":
        prog.status, prog.completed_at = "completed", utcnow()
        prog.just_done = True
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


def _lesson_points(ls):
    """Castle points a completed lesson adds (set by the admin, see app/points.py)."""
    from ..points import setting
    return setting("points_task" if ls.kind == "task" else "points_lesson")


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
    if status == "completed" and ls.quiz:
        status = "started"  # a lesson with checked questions is done once she passes them (see quiz())
    prog = _save_progress(ls, status, data.get("seconds", 0))
    earned = _lesson_points(ls) if prog.just_done else 0
    if request.is_json:
        return jsonify({"status": prog.status, "points": earned, "just_done": bool(prog.just_done)})
    return redirect(url_for("courses.lesson", lesson_id=ls.id, **({"done": 1} if prog.just_done else {})))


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
        passed = not ls.quiz or _passed(ls)
        prog = _save_progress(ls, "completed" if passed else "started", submission=text)
        flash(t("course.submitted") if passed else t("quiz.answer_too"), "success" if passed else "info")
        if prog.just_done:
            return redirect(url_for("courses.lesson", lesson_id=ls.id, done=1))
    return redirect(url_for("courses.lesson", lesson_id=ls.id))


def _passed(ls):
    from .tasks import pass_mark
    prog = LessonProgress.query.filter_by(user_id=current_user.id, lesson_id=ls.id).first()
    return bool(prog and prog.score is not None and prog.score >= pass_mark(ls))


@bp.route("/lesson/<int:lesson_id>/quiz", methods=["POST"])
@member_access_required
def quiz(lesson_id):
    """She answers the lesson's questions; the platform marks them at once and keeps her best score."""
    import json
    from .tasks import lesson_questions, grade, pass_mark
    ls = db.get_or_404(Lesson, lesson_id)
    if not can_view_course(ls.module.program) or not ConfirmForm().validate_on_submit():
        abort(403)
    if not ls.is_released() and not _is_teacher():
        abort(404)
    questions = lesson_questions(ls)
    if not questions:
        abort(404)
    answers = {i: (request.form.get(f"q{i}") or "").strip()[:200] for i in range(len(questions))}
    res = grade(questions, answers)
    prog = LessonProgress.query.filter_by(user_id=current_user.id, lesson_id=ls.id).first()
    if not prog:
        prog = LessonProgress(user_id=current_user.id, lesson_id=ls.id, status="started", watched_seconds=0)
        db.session.add(prog)
    prog.attempts = (prog.attempts or 0) + 1
    prog.score = max(prog.score or 0, res["score"]) if prog.score is not None else res["score"]
    prog.answers = json.dumps({str(k): v for k, v in answers.items()}, ensure_ascii=False)
    db.session.commit()
    passed = res["score"] >= pass_mark(ls)
    just = False
    if passed:
        prog = _save_progress(ls, "completed")
        just = bool(prog.just_done)
    flash(t("quiz.result_pass" if passed else "quiz.result_try", right=res["right"], total=res["total"],
            score=res["score"], need=pass_mark(ls)), "success" if passed else "info")
    return redirect(url_for("courses.lesson", lesson_id=ls.id, checked=1, **({"done": 1} if just else {})) + "#quiz")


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


# ---------------- course media (only through the platform) ----------------
def _is_teacher():
    return current_user.is_staff or current_user.has_role("trainer")


def _member_file(file_id):
    """The file, after the same checks as the lesson page: active membership (decorator), enrolled in the
    course, lesson released (staff and trainers can preview), file finished processing."""
    lf = db.get_or_404(LessonFile, file_id)
    ls = lf.lesson
    if ls is None:
        abort(404)   # Book Club PDFs are served by bookclub.routes
    if not can_view_course(ls.module.program):
        abort(403)
    if not ls.is_released() and not _is_teacher():
        abort(404)
    if lf.status != "ready" or not lf.key:
        abort(404)
    return lf


def _private(resp):
    resp.headers["Cache-Control"] = "private, max-age=3600"
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["X-Robots-Tag"] = "noindex, nofollow"
    if resp.status_code != 302:   # local file: other websites may not embed it
        resp.headers["Cross-Origin-Resource-Policy"] = "same-origin"
    return resp


@bp.route("/file/<int:file_id>")
@member_access_required
def media(file_id):
    from ..storage import get_storage
    lf = _member_file(file_id)
    download = request.args.get("dl") == "1"
    if download and not (lf.allow_download or lf.kind == "doc" or _is_teacher()):
        abort(403)
    if lf.kind == "pdf" and not download and not _is_teacher():
        abort(403)   # members read PDFs page by page; the original is only for files the trainer allows
    store = get_storage(lf.storage)
    name = lf.original_name or f"lesson-{lf.lesson_id}.{lf.key.rsplit('.', 1)[-1]}"
    if lf.kind in ("video", "audio", "pdf") and not name.lower().endswith("." + lf.key.rsplit(".", 1)[-1]):
        name = name.rsplit(".", 1)[0] + "." + lf.key.rsplit(".", 1)[-1]   # converted files keep a matching ending
    return _private(store.serve(lf.key, lf.mime, download_name=name, as_attachment=download or lf.kind == "doc"))


@bp.route("/file/<int:file_id>/page/<int:n>")
@member_access_required
def media_page(file_id, n):
    from ..storage import get_storage
    lf = _member_file(file_id)
    if lf.kind != "pdf" or not 1 <= n <= (lf.pages or 0):
        abort(404)
    return _private(get_storage(lf.storage).serve(lf.page_key(n), "image/webp"))
