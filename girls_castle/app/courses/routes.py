from flask import Blueprint, render_template, request, redirect, url_for, flash, abort, jsonify, current_app
from flask_login import login_required, current_user

from ..decorators import course_access_required, member_access_required
from ..extensions import db, limiter
from ..forms import ConfirmForm
from ..i18n import format_date, translate as t
from ..models import Program, Lesson, LessonProgress, Enrollment, Batch, ProgressRecord, LessonFile, PAID_ENROLLMENT
from ..models.base import utcnow
from datetime import timedelta
from ..services import check_achievements, course_certificate, issue_course_certificate, notify

bp = Blueprint("courses", __name__)


def can_view_course(program):
    """Tower 1 is paid: the course opens only once her payment is confirmed (seat "active" or "completed").
    Tower 2 courses (Program.tower == 2) are free: they open once she presses "Start this course" (app/my_courses.py)."""
    if current_user.is_staff or current_user.has_role("trainer"):
        return True
    if program.is_free:
        from ..my_courses import has_joined
        return has_joined(current_user, program)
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


@bp.route("/mine")
@course_access_required
def mine():
    """My courses (Tower 1): only the courses she is enrolled in. With no course yet she goes to the list of open
    courses to choose one."""
    from ..my_courses import tower1, sees_everything
    m = tower1(current_user)
    if not (m["current"] or m["waiting"] or m["previous"]) and not sees_everything(current_user):
        return redirect(url_for("programs.index"))
    return render_template("courses/mine.html", m=m, staff=sees_everything(current_user))


@bp.route("/<slug>/join", methods=["POST"])
@member_access_required
def join(slug):
    """Start a free Tower 2 course: it joins her list in the learning center."""
    program = Program.query.filter_by(slug=slug, is_published=True).first_or_404()
    if not program.is_free or not ConfirmForm().validate_on_submit():
        abort(400)
    from ..my_courses import join as join_course
    if join_course(current_user, program):
        from ..i18n import get_locale
        flash(t("mine.joined", name=program.t("name", get_locale())), "success")
    return redirect(url_for("courses.course", slug=slug))


@bp.route("/<slug>/leave", methods=["POST"])
@member_access_required
def leave(slug):
    program = Program.query.filter_by(slug=slug).first_or_404()
    if not program.is_free or not ConfirmForm().validate_on_submit():
        abort(400)
    from ..my_courses import leave as leave_course
    leave_course(current_user, program)
    flash(t("mine.left"), "info")
    return redirect(url_for("learning.index") + "#t2-courses")


@bp.route("/<slug>")
@course_access_required
def course(slug):
    program = Program.query.filter_by(slug=slug).first_or_404()
    if not can_view_course(program):
        if program.is_free:     # a free course she has not started yet: what it is, and the "Start" button
            lessons = [ls for m in program.modules for ls in m.lessons if ls.is_released()]
            return render_template("courses/free_join.html", program=program, lessons=len(lessons), confirm=ConfirmForm())
        flash(t("course.awaiting_payment") if awaiting_payment(program) else t("course.enroll_first"), "info")
        return redirect(url_for("programs.detail", slug=slug))
    from .tasks import todays_tasks, achievement
    from .progress import daily, overall
    from .classmates import classmates
    from .circle import my_circles
    from ..cheers import by_lesson, week_counts
    from .completion import state
    p = course_progress(current_user.id, program)
    marks = by_lesson(current_user, program)
    released = [ls for m in program.modules for ls in m.lessons if ls.is_released()]
    return render_template("courses/course.html", program=program, p=p, visible=visible_lessons,
                           today=todays_tasks(released, p["status"]), ach=achievement(current_user.id, program, p),
                           daily=daily(program, p["status"]), whole=overall(current_user.id, program, p["status"]),
                           mates=classmates(current_user, program), circles=my_circles(current_user, program),
                           cheers=marks, cheer_week=week_counts(marks),
                           fin=state(current_user.id, program),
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
    from ..study import course_minutes, today_left, MIN_MINUTES, DAILY_CAP_MINUTES, IDLE_MINUTES
    study = {"total": course_minutes(current_user.id).get(program.id, 0), "left": today_left(current_user.id, program.id),
             "min": MIN_MINUTES, "cap": DAILY_CAP_MINUTES, "idle": IDLE_MINUTES}
    return {"together": {"rows": rows, "minutes": SESSION_MINUTES, "study": study,
                         "can_schedule": current_user.is_staff or current_user.has_role("trainer"),
                         "min_start": to_local(utcnow(), off).strftime("%Y-%m-%dT%H:%M")}}


@bp.route("/<slug>/session", methods=["POST"])
@member_access_required
@limiter.limit("6 per hour")
def propose_session(slug):
    """The trainer (or the team) schedules a free 25-minute group session about a Tower 2 course or lesson.
    Members join the sessions; they do not create them."""
    from ..tower2_courses import create_session, local_to_utc
    from ..events.timing import parse_offset, member_offset
    program = Program.query.filter_by(slug=slug).first_or_404()
    if not program.is_free or not ConfirmForm().validate_on_submit():
        abort(403)
    if not (current_user.is_staff or current_user.has_role("trainer")):
        abort(403)      # Tower 2 group sessions are scheduled by the specialist trainer / the team only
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
@course_access_required
def lesson(lesson_id):
    ls = db.get_or_404(Lesson, lesson_id)
    program = ls.module.program
    if not can_view_course(program):
        if program.is_free:
            return redirect(url_for("courses.course", slug=program.slug))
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
    partner = live = None
    if ls.slot in ("partner", "live"):
        from . import partners
        batch = partners.student_batch(current_user.id, program)
        if ls.slot == "partner" and batch:
            partner = partners.partner_status(current_user.id, ls, batch)
            if partner["pair"]:
                from . import partner_away
                st = partner_away.state(current_user.id, ls, partner["pair"])
                partner["max"] = partners.pair_minutes(partner["pair"])
                partner["away"] = {"text": partner_away.note(st), "can": st["can"]}
        elif ls.slot == "live" and ls.live_session is not None:
            partners.sync_attendance(ls)
            live = {"sess": ls.live_session, "open": partners.live_window(ls.live_session)[0],
                    "starts": ls.live_session.starts_at + timedelta(hours=3)}
        db.session.commit()
        if partner and partner["just_done"]:
            return redirect(url_for("courses.well_done", lesson=ls.id))
        prog = LessonProgress.query.filter_by(user_id=current_user.id, lesson_id=ls.id).first()
    from . import summary_score
    from ..cheers import of
    return render_template("courses/lesson.html", ls=ls, cheers=of(prog), program=program, prog=prog, nxt=nxt, prv=prv,
                           first_mark=summary_score.for_student(ls, prog),
                           summary_checked=summary_score.applies(ls) and summary_score.mode() != "off",
                           partner=partner, live=live,
                           p=course_progress(current_user.id, program), confirm=ConfirmForm(),
                           questions=questions, mine=mine, checked=checked, need=pass_mark(ls),
                           **_together(program, ls))


@bp.route("/lesson/<int:lesson_id>/study/start", methods=["POST"])
@member_access_required
@limiter.limit("30 per hour")
def study_start(lesson_id):
    """Tower 2 self-study: open the timer for this lesson (app/study.py)."""
    from ..study import start, today_left
    ls = db.get_or_404(Lesson, lesson_id)
    program = ls.module.program
    if not program.is_free or not ls.is_released():
        abort(404)
    if not can_view_course(program):
        abort(403)          # she presses "Start this course" first (app/my_courses.py)
    s = start(current_user, ls)
    return jsonify({"sid": s.id, "finish": url_for("courses.study_finish", session_id=s.id),
                    "today_left": today_left(current_user.id, program.id)})


@bp.route("/study/<int:session_id>/finish", methods=["POST"])
@member_access_required
@limiter.limit("60 per hour")
def study_finish(session_id):
    """Close the self-study timer: one small request with her active seconds (JSON, or a form sent by
    navigator.sendBeacon when she leaves the page). The server decides the minutes (app/study.py)."""
    from ..study import finish
    data = request.get_json(silent=True) or request.form
    out = finish(current_user, session_id, data.get("seconds", 0))
    from ..journey import fmt_hm
    from ..i18n import get_locale
    out["course_total_label"] = fmt_hm(out["course_total"], get_locale())
    if out["minutes"]:
        from ..journey import practice_time
        out["total_week"] = practice_time(current_user)["week"]
    return jsonify(out)


def _save_progress(ls, status, seconds=0, submission=None):
    from .tasks import progress_row
    prog = progress_row(current_user.id, ls.id)
    prog.watched_seconds = max(prog.watched_seconds or 0, int(seconds or 0))
    if submission is not None:
        prog.submission = submission
    prog.just_done = False
    if status == "completed" and prog.status != "completed":
        prog.status, prog.completed_at = "completed", utcnow()
        prog.is_late = ls.is_late(prog.completed_at)
        prog.just_done = True
        db.session.add(ProgressRecord(user_id=current_user.id, kind="activity", note=f"Lesson: {ls.title_en}"))
        db.session.flush()
        check_achievements(current_user)
        db.session.commit()
        program = ls.module.program
        from .completion import issued_early, state
        cert = course_certificate(current_user, program)
        if (cert is None or issued_early(cert)) and state(current_user.id, program)["finished"]:
            notify(current_user.id, "notif.certificate_ready", url_for("courses.certificate", slug=program.slug),
                   program=program.name_en, program_ar=program.name_ar)
    db.session.commit()
    return prog


def _lesson_points(ls, prog=None):
    """Castle points a completed lesson adds (set by the admin, see app/points.py). A task sent after its due date
    earns the smaller "late" value."""
    from ..points import setting
    if ls.kind == "task" and prog is not None and prog.is_late:
        return setting("points_task_late")
    return setting("points_task" if ls.kind == "task" else "points_lesson")


@bp.route("/lesson/<int:lesson_id>/progress", methods=["POST"])
@course_access_required
def progress(lesson_id):
    """Called by the video player (started / completed) and by the 'mark as done' button."""
    ls = db.get_or_404(Lesson, lesson_id)
    if not can_view_course(ls.module.program):
        abort(403)
    data = request.get_json(silent=True) or request.form
    status = data.get("status")
    if status not in ("started", "completed"):
        abort(400)
    if status == "completed" and (ls.kind == "task" or ls.slot in ("partner", "live")):
        abort(400)  # tasks are completed by submitting work; partner calls by talk time or partner_done(); live sessions by attendance
    if status == "completed" and ls.quiz:
        status = "started"  # a lesson with checked questions is done once she passes them (see quiz())
    prog = _save_progress(ls, status, data.get("seconds", 0))
    earned = _lesson_points(ls, prog) if prog.just_done else 0
    if request.is_json:
        out = {"status": prog.status, "points": earned}
        if prog.just_done:
            out["done_url"] = url_for("courses.well_done", lesson=ls.id)
        return jsonify(out)
    if prog.just_done:
        return redirect(url_for("courses.well_done", lesson=ls.id))
    return redirect(url_for("courses.lesson", lesson_id=ls.id))


@bp.route("/lesson/<int:lesson_id>/submit", methods=["POST"])
@course_access_required
def submit(lesson_id):
    ls = db.get_or_404(Lesson, lesson_id)
    if not can_view_course(ls.module.program) or not ConfirmForm().validate_on_submit():
        abort(403)
    text = (request.form.get("submission") or "").strip()[:5000]
    if ls.is_closed() and not _is_teacher():
        flash(t("due.closed"), "error")
    elif ls.records:
        flash(t("rec.use_button"), "info")      # recording tasks are sent with the record button
    elif ls.slot in ("partner", "live"):
        abort(400)                              # done by themselves (talk time / attendance)
    elif len(text) < 2:
        flash(t("v.required"), "error")
    else:
        passed = not ls.quiz or _passed(ls)
        prog = _save_progress(ls, "completed" if passed else "started", submission=text)
        if prog.just_done:
            if ls.teacher_checked:
                _tell_trainers(ls, prog)
            return redirect(url_for("courses.well_done", lesson=ls.id))
        if passed and ls.teacher_checked and prog.teacher_score is None:
            _tell_trainers(ls, prog)      # she sent a new version before the trainer marked it
        flash(t("course.submitted") if passed else t("quiz.answer_too"), "success" if passed else "info")
    return redirect(url_for("courses.lesson", lesson_id=ls.id))


@bp.route("/lesson/<int:lesson_id>/record", methods=["POST"])
@course_access_required
@limiter.limit("40 per hour")
def record(lesson_id):
    """Her voice recording for a recording task (the weekly presentation, the daily challenge): one small file and its
    length in seconds. A daily challenge counts as done once the recording is as long as the day's minutes; the
    presentation counts as done when sent and waits for the trainer's mark. Answers JSON for static/js/recorder.js."""
    from . import recording
    from .week_plan import MIN_RECORD
    ls = db.get_or_404(Lesson, lesson_id)
    if not can_view_course(ls.module.program) or not ConfirmForm().validate_on_submit():
        abort(403)
    if not ls.records or (not ls.is_released() and not _is_teacher()):
        abort(404)
    if ls.is_closed() and not _is_teacher():
        return jsonify({"ok": False, "error": t("due.closed")}), 400
    seconds = request.form.get("seconds", type=int) or 0
    if seconds < MIN_RECORD:
        return jsonify({"ok": False, "error": t("rec.too_short")}), 400
    from .tasks import progress_row
    prog = progress_row(current_user.id, ls.id)
    if prog.teacher_score is not None:      # the trainer's mark belongs to the recording she heard
        db.session.rollback()
        return jsonify({"ok": False, "error": t("rec.locked")}), 400
    try:
        recording.save(prog, request.files.get("audio"), seconds)
    except ValueError as exc:
        db.session.rollback()
        return jsonify({"ok": False, "error": t(str(exc))}), 400
    db.session.commit()
    need = ls.record_seconds or 0
    if seconds < need:
        return jsonify({"ok": True, "done": False, "seconds": seconds,
                        "message": t("rec.saved_short", need=recording.length(need), have=recording.length(seconds))})
    prog = _save_progress(ls, "completed")
    if ls.teacher_checked:
        _tell_trainers(ls, prog)
    out = {"ok": True, "done": True, "seconds": seconds, "message": t("rec.saved")}
    if prog.just_done:
        out["done_url"] = url_for("courses.well_done", lesson=ls.id)
    return jsonify(out)


@bp.route("/lesson/<int:lesson_id>/record/delete", methods=["POST"])
@course_access_required
@limiter.limit("40 per hour")
def record_delete(lesson_id):
    """She deletes her own recording so she can send a new one. Not once the trainer has marked it (the mark belongs
    to that recording), and not after the task closed (she could not send another)."""
    from . import recording
    ls = db.get_or_404(Lesson, lesson_id)
    if not can_view_course(ls.module.program) or not ConfirmForm().validate_on_submit():
        abort(403)
    # locked so that a mark the trainer is saving at this moment is seen here
    prog = LessonProgress.query.filter_by(user_id=current_user.id, lesson_id=ls.id).with_for_update().first()
    if not ls.records or not prog or not prog.audio_key:
        flash(t("rec.nothing"), "info")
    elif prog.teacher_score is not None:
        flash(t("rec.locked"), "error")
    elif ls.is_closed() and not _is_teacher():
        flash(t("due.closed"), "error")
    else:
        recording.withdraw(prog)
        flash(t("rec.deleted"), "success")
    return redirect(url_for("courses.lesson", lesson_id=ls.id))


@bp.route("/lesson/<int:lesson_id>/partner-room")
@course_access_required
def partner_room(lesson_id):
    """Open today's partner-call room for her pair (made on first use)."""
    from . import partners
    ls = db.get_or_404(Lesson, lesson_id)
    program = ls.module.program
    if ls.slot != "partner" or not can_view_course(program) or not ls.is_released():
        abort(404)
    batch = partners.student_batch(current_user.id, program)
    pair = partners.my_pair(current_user.id, ls, batch) if batch else None
    if not pair:
        flash(t("partner.no_pair"), "info")
        return redirect(url_for("courses.lesson", lesson_id=ls.id))
    if ls.is_closed():
        flash(t("due.closed"), "error")
        return redirect(url_for("courses.lesson", lesson_id=ls.id))
    if partners.call_over(pair):
        flash(t("partner.time_over", n=pair.room.duration_minutes or partners.pair_minutes(pair)), "info")
        return redirect(url_for("courses.lesson", lesson_id=ls.id))
    room = partners.pair_room(pair, current_user.id)
    db.session.commit()
    return redirect(url_for("practice.room", room_id=room.id))


@bp.route("/lesson/<int:lesson_id>/partner-absent", methods=["POST"])
@course_access_required
def partner_absent(lesson_id):
    """"My partner is absent": she joins another pair of the same day (app/courses/partner_away.py). The room page
    asks with fetch and gets {"url"} to go to, or {"text"} to show."""
    from . import partner_away, partners
    ls = db.get_or_404(Lesson, lesson_id)
    program = ls.module.program
    if not can_view_course(program) or not ConfirmForm().validate_on_submit():
        abort(403)
    if ls.slot != "partner" or not ls.is_released():
        abort(404)
    batch = partners.student_batch(current_user.id, program)
    result, pair = partner_away.join_other(current_user.id, ls, batch) if batch else ("no", None)
    db.session.commit()
    here = url_for("courses.lesson", lesson_id=ls.id)
    url = url_for("practice.room", room_id=pair.room_id) if result == "moved" else None
    if result == "moved":
        text = t("away.p_moved")
    elif result == "none":
        text = t("away.p_searching")
    else:
        text = (partner_away.note(partner_away.state(current_user.id, ls, pair)) if pair else "") or t("away.p_no")
    if request.accept_mimetypes.best == "application/json":
        return jsonify({"url": url, "text": text})
    flash(text, "success" if url else "info")
    return redirect(url or here)


@bp.route("/lesson/<int:lesson_id>/partner-done", methods=["POST"])
@course_access_required
def partner_done(lesson_id):
    """"Done" button of the partner call: she talked with someone other than her assigned partner, so there is no talk
    time in the pair's room to count. Her word is enough; the trainer sees it on the day's pairs page."""
    ls = db.get_or_404(Lesson, lesson_id)
    if not can_view_course(ls.module.program) or not ConfirmForm().validate_on_submit():
        abort(403)
    if ls.slot != "partner" or not ls.is_released():
        abort(404)
    if ls.is_closed():
        flash(t("due.closed"), "error")
    elif _save_progress(ls, "completed").just_done:
        return redirect(url_for("courses.well_done", lesson=ls.id))
    return redirect(url_for("courses.lesson", lesson_id=ls.id))


@bp.route("/live/<int:lesson_id>")
@course_access_required
def live_join(lesson_id):
    """Join a live session: the trainer's external link, or the batch's private platform room (opens 15 minutes
    before the start)."""
    from . import partners
    ls = db.get_or_404(Lesson, lesson_id)
    program = ls.module.program
    if ls.slot != "live" or ls.live_session is None or not can_view_course(program):
        abort(404)
    if ls.video_url:
        return redirect(ls.video_url)
    is_open, _end = partners.live_window(ls.live_session)
    if not is_open and not _is_teacher():
        flash(t("live.not_open"), "info")
        return redirect(url_for("courses.lesson", lesson_id=ls.id))
    room = partners.live_room(ls.live_session, ls, current_user.id)
    if not room.is_open and _is_teacher():
        room.is_open = True
    db.session.commit()
    return redirect(url_for("practice.room", room_id=room.id))


@bp.route("/recording/<int:progress_id>")
@login_required
def recording_file(progress_id):
    """Play a recording: only the student who sent it, her batch's trainer and the admins."""
    from . import recording
    from ..admin.routes import _can_see_work
    prog = db.get_or_404(LessonProgress, progress_id)
    if not prog.audio_key:
        abort(404)
    mine = prog.user_id == current_user.id
    if not mine and not (_is_teacher() and _can_see_work(prog.lesson.module.program, prog.user_id)):
        abort(404)
    return _private(recording.serve(prog))


def _tell_trainers(ls, prog):
    """A task the trainer marks herself was sent in: tell the trainer of her batch (once per sending). A batch without
    a trainer: the admins, since nobody else may open it. A free course has no batches of its own: its trainers."""
    from ..models import Role, User
    program = ls.module.program
    hers = [b for b in program.batches if program.is_free or any(
        e.user_id == current_user.id and e.status in PAID_ENROLLMENT for e in b.enrollments)]
    trainers = {b.instructor.user_id for b in hers if b.instructor and b.instructor.user_id}
    if program.is_free and program.lead_instructor and program.lead_instructor.user_id:
        trainers.add(program.lead_instructor.user_id)
    if not trainers:
        trainers = {u.id for u in User.query.join(Role).filter(Role.name.in_(("super_admin", "admin")),
                                                             User.is_active_account.is_(True))}
    for uid in trainers - {current_user.id}:
        notify(uid, "notif.task_to_grade", url_for("admin.grading", program_id=program.id) + f"#p{prog.id}",
               name=current_user.full_name, title=ls.title_en, title_ar=ls.title_ar)
    db.session.commit()


def _passed(ls):
    from .tasks import pass_mark
    prog = LessonProgress.query.filter_by(user_id=current_user.id, lesson_id=ls.id).first()
    return bool(prog and prog.score is not None and prog.score >= pass_mark(ls))


@bp.route("/lesson/<int:lesson_id>/quiz", methods=["POST"])
@course_access_required
def quiz(lesson_id):
    """She answers the lesson's questions; the platform marks them at once and keeps her best score."""
    import json
    from .tasks import lesson_questions, grade, pass_mark, progress_row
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
    prog = progress_row(current_user.id, ls.id)
    prog.attempts = (prog.attempts or 0) + 1
    prog.score = max(prog.score or 0, res["score"]) if prog.score is not None else res["score"]
    prog.answers = json.dumps({str(k): v for k, v in answers.items()}, ensure_ascii=False)
    db.session.commit()
    passed = res["score"] >= pass_mark(ls)
    if passed:
        prog = _save_progress(ls, "completed")
        if prog.just_done:
            return redirect(url_for("courses.well_done", lesson=ls.id))
    flash(t("quiz.result_pass" if passed else "quiz.result_try", right=res["right"], total=res["total"],
            score=res["score"], need=pass_mark(ls)), "success" if passed else "info")
    return redirect(url_for("courses.lesson", lesson_id=ls.id, checked=1) + "#quiz")


@bp.route("/well-done")
@course_access_required
def well_done():
    """The congratulation screen after a lesson, a task or a challenge (Tower 1 or 2) is done: what she finished,
    the castle points, what she has done today (with the tower of each), how far she is in the course and what is
    next. Opens only for something she has really finished."""
    from ..achievement import today_done, course_progress as course_ach
    from ..journey import practice_time
    from ..points import setting
    from ..models import Challenge, ChallengeEntry
    item = tower = program = nxt = None
    kind, points, minutes, awaiting = "lesson", 0, None, False
    lesson_id, challenge_id = request.args.get("lesson", type=int), request.args.get("challenge", type=int)
    if lesson_id:
        ls = db.get_or_404(Lesson, lesson_id)
        prog = LessonProgress.query.filter_by(user_id=current_user.id, lesson_id=ls.id, status="completed").first()
        if not prog or not can_view_course(ls.module.program):
            return redirect(url_for("courses.lesson", lesson_id=ls.id))
        item, program, tower, kind = ls, ls.module.program, (ls.module.program.tower or 1), ("task" if ls.kind == "task" else "lesson")
        points, awaiting = _lesson_points(ls, prog), prog.awaiting_grade
        p = course_progress(current_user.id, program)
        flat = [x for m in program.modules for x in m.lessons if x.is_released()]
        nxt = next((x for x in flat if p["status"].get(x.id) != "completed"), None)
        from .progress import overall
        pct = overall(current_user.id, program, p["status"])["pct"]      # the same number as on the course page
    elif challenge_id:
        c = db.get_or_404(Challenge, challenge_id)
        e = ChallengeEntry.query.filter_by(challenge_id=c.id, user_id=current_user.id).first()
        if not e or not e.finished:
            return redirect(url_for("learning.challenge", challenge_id=c.id))
        item, program, tower = c, c.program, (1 if c.program_id else 2)
        kind, points, minutes = ("coach" if e.coach_seconds else "challenge"), setting("points_challenge"), e.practice_minutes()
        pct = course_ach(current_user, c.program_id)["percent"] if c.program_id else None
    else:
        return redirect(url_for("member.dashboard"))
    return render_template("courses/well_done.html", item=item, kind=kind, tower=tower, program=program, nxt=nxt,
                           points=points, minutes=minutes, awaiting=awaiting, pct=pct, done=today_done(current_user),
                           tm=practice_time(current_user))


@bp.route("/<slug>/certificate", methods=["GET", "POST"])
@login_required
def certificate(slug):
    """Claim the certificate once the course is really finished (app/courses/completion.py). A certificate claimed
    before her batch ended is renewed at the end, cancelled or not: same code, new date, name and lesson count."""
    from .completion import issued_early, state
    program = Program.query.filter_by(slug=slug).first_or_404()
    if not can_view_course(program):
        abort(403)
    existing = course_certificate(current_user, program)
    early = existing is not None and issued_early(existing)
    if existing and not early:
        return redirect(url_for("main.verify_certificate", code=existing.code))
    p = state(current_user.id, program)
    if not p["finished"]:
        flash(t("cert.at_end", date=format_date(p["ends_on"])) if p["ends_on"]
              else t("cert.not_yet", done=p["done"], total=p["total"]), "info")
        return redirect(url_for("courses.course", slug=slug))
    form = ConfirmForm()
    if request.method == "POST":
        if not form.validate_on_submit():
            abort(400)
        name = " ".join((request.form.get("name") or "").split())[:90]
        if len(name) < 3:
            flash(t("cert.name_needed"), "error")
            return redirect(request.url)
        if early:
            cert = existing
            cert.name, cert.lessons_done, cert.created_at, cert.revoked = name, p["done"], utcnow(), False
        else:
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
    """The file, after the same checks as the lesson page: membership or a confirmed seat (decorator), enrolled in the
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
@course_access_required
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
@course_access_required
def media_page(file_id, n):
    from ..storage import get_storage
    lf = _member_file(file_id)
    if lf.kind != "pdf" or not 1 <= n <= (lf.pages or 0):
        abort(404)
    return _private(get_storage(lf.storage).serve(lf.page_key(n), "image/webp"))
