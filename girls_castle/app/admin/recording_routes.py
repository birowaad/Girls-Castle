"""Admin > a member's voice recordings: listen (templates/partials/_player.html) and delete.

Two kinds: recordings she sent for course tasks (LessonProgress.audio_key, app/courses/recording.py) and her placement
test answers (PlacementAttempt.audio_files). Deleting always goes through a page that says what will happen and asks for
an optional reason; she gets a notification with it.

Course tasks, who may delete: the course's trainers and the admins while the recording has no mark; once it is marked it
is locked and only admins can delete it. What happens to the task:
  redo  the task goes back to "not done", its points and mark are taken back until she sends a new recording
        (same as when she deletes it herself)
  keep  only the voice file goes; the finished task, its points and its mark stay. Not offered while the recording is
        too short to count or still waits for a mark, because nobody could mark it any more.
Placement answers: admins only; the scores and the level stay.
"""
import os

from flask import abort, current_app, flash, redirect, render_template, request, url_for
from flask_login import current_user

from ..courses import recording
from ..decorators import role_required
from ..extensions import db
from ..forms import ConfirmForm
from ..i18n import translate as t
from ..models import CourseModule, Lesson, LessonProgress, PlacementAttempt, PlacementAudio
from ..services import notify
from .routes import ALL_STAFF, STAFF, _can_see_work, _confirm, bp

REASON_MAX = 150


def member_recordings(user):
    """What the member page shows: her task recordings in the courses this user runs, newest first, and (admins) her
    placement answers as [(attempt, [answer number])]."""
    rows = (LessonProgress.query.join(Lesson, Lesson.id == LessonProgress.lesson_id)
            .join(CourseModule, CourseModule.id == Lesson.module_id)
            .filter(LessonProgress.user_id == user.id, LessonProgress.audio_key.isnot(None)).all())
    allowed = {}
    for r in rows:
        program = r.lesson.module.program
        if program.id not in allowed:
            allowed[program.id] = _can_see_work(program, user.id)
    rows = [r for r in rows if allowed[r.lesson.module.program_id]]
    rows.sort(key=lambda r: r.completed_at or r.updated_at, reverse=True)
    tests = []
    if current_user.has_role(*STAFF):
        for a in PlacementAttempt.query.filter_by(user_id=user.id).order_by(PlacementAttempt.id.desc()):
            answers = [n for n, name in enumerate(a.audio_list()) if name]
            if answers:
                tests.append((a, answers))
    return {"tasks": rows, "tests": tests}


def _back(default):
    """The page she came from, only inside this site."""
    target = request.form.get("next") or request.args.get("next") or ""
    return target if target.startswith("/") and target[1:2] not in ("/", "\\") else default


def _reason():
    """One line; "|" separates the notification's values, so it can't be part of one."""
    return " ".join((request.form.get("reason") or "").replace("|", "/").split())[:REASON_MAX]


def _tell(user_id, key, link, reason, **names):
    if reason:
        notify(user_id, key + "_why", link, reason=reason, **names)
    else:
        notify(user_id, key, link, **names)


def _log(what, user_id, how):
    current_app.logger.info("RECORDING deleted: %s of user %s (%s) by %s", what, user_id, how, current_user.id)


@bp.route("/recordings/<int:progress_id>/delete", methods=["GET", "POST"])
@role_required(*ALL_STAFF)
def recording_delete(progress_id):
    q = LessonProgress.query.filter_by(id=progress_id)
    if request.method == "POST":
        _confirm()
        q = q.with_for_update()       # a mark or a new recording saved at this moment is seen here
    prog = q.first_or_404()
    ls = prog.lesson
    program = ls.module.program
    if not _can_see_work(program, prog.user_id):
        abort(403)
    back = _back(url_for("admin.member_detail", user_id=prog.user_id))
    marked = prog.teacher_score is not None
    if not prog.audio_key:
        flash(t("rec.nothing"), "info")
        return redirect(back)
    if marked and not current_user.has_role(*STAFF):
        flash(t("recadm.locked"), "error")
        return redirect(back)
    can_keep = prog.status == "completed" and not prog.awaiting_grade
    seen = f"{prog.audio_key}:{prog.teacher_score}"       # what this page describes
    if request.method == "POST":
        if request.form.get("seen") != seen:
            db.session.rollback()
            flash(t("recadm.changed"), "error")
            return redirect(url_for("admin.recording_delete", progress_id=progress_id, next=back))
        mode = request.form.get("mode")
        if mode not in ("redo", "keep") or (mode == "keep" and not can_keep):
            abort(400)
        user_id, name = prog.user_id, prog.user.first_name
        _tell(user_id, f"notif.rec_{mode}", url_for("courses.lesson", lesson_id=ls.id), _reason(),
              title=(ls.title_en or "")[:100], title_ar=(ls.title_ar or "")[:100])     # all values share 400 letters
        (recording.withdraw if mode == "redo" else recording.drop_file)(prog)
        _log(f"task {ls.id}", user_id, mode)
        flash(t(f"recadm.done_{mode}", name=name), "success")
        return redirect(back)
    return render_template("admin/recording_delete.html", user=prog.user, prog=prog, ls=ls, program=program, back=back,
                           marked=marked, can_keep=can_keep, seen=seen, confirm=ConfirmForm(), reason_max=REASON_MAX)


@bp.route("/placements/<int:attempt_id>/recordings/<int:n>/delete", methods=["GET", "POST"])
@role_required(*STAFF)
def placement_recording_delete(attempt_id, n):
    a = db.get_or_404(PlacementAttempt, attempt_id)
    files = a.audio_list()
    back = _back(url_for("admin.member_detail", user_id=a.user_id))
    if n >= len(files) or not files[n]:
        flash(t("rec.nothing"), "info")
        return redirect(back)
    if request.method == "POST":
        _confirm()
        old, files[n] = files[n], ""
        a.audio_files = ",".join(files)
        PlacementAudio.query.filter_by(attempt_id=a.id, n=n).delete(synchronize_session=False)
        _tell(a.user_id, "notif.rec_test", url_for("placement.result", attempt_id=a.id), _reason(), n=n + 1)
        db.session.commit()
        if not old.startswith("db:"):       # older attempts kept their files on disk
            try:
                os.remove(os.path.join(current_app.config["UPLOAD_FOLDER"], old))
            except OSError as exc:
                current_app.logger.warning("Placement recording delete failed: %s", exc)
        _log(f"placement {a.id} answer {n + 1}", a.user_id, "file")
        flash(t("recadm.done_keep", name=a.user.first_name), "success")
        return redirect(back)
    return render_template("admin/recording_delete.html", user=a.user, attempt=a, n=n, back=back,
                           confirm=ConfirmForm(), reason_max=REASON_MAX)
