import json

from flask import Blueprint, render_template, request, jsonify, abort, url_for, current_app, send_from_directory
from flask_login import login_required, current_user

from ..extensions import db, limiter
from ..models import PlacementAttempt, User, Role
from ..services import notify
from ..uploads import save_upload
from .scoring import QUESTIONS, TASKS, score_quiz, score_speaking, level_for

bp = Blueprint("placement", __name__)

# A member may take the test again after this many days, so a new level reflects real progress.
RETAKE_DAYS = 30


def _last_attempt(user_id):
    return (PlacementAttempt.query.filter_by(user_id=user_id)
            .order_by(PlacementAttempt.created_at.desc()).first())


def _next_allowed(last):
    """When she may take the test again (None = now). Staff can always test, e.g. to try it out."""
    from datetime import timedelta
    from ..models.base import utcnow
    if last is None or current_user.has_role("super_admin", "admin", "trainer"):
        return None
    days = int(current_app.config.get("PLACEMENT_RETAKE_DAYS", RETAKE_DAYS))
    when = last.created_at + timedelta(days=days)
    return when if when > utcnow() else None


@bp.route("/")
@login_required
def test():
    last = _last_attempt(current_user.id)
    wait_until = _next_allowed(last)
    current_level = current_user.profile.english_level if current_user.profile else None
    return render_template("placement/test.html", questions=QUESTIONS, tasks=TASKS, last=last,
                           wait_until=wait_until, current_level=current_level,
                           retake_days=int(current_app.config.get("PLACEMENT_RETAKE_DAYS", RETAKE_DAYS)))


@bp.route("/submit", methods=["POST"])
@login_required
@limiter.limit("5 per hour")
def submit():
    if _next_allowed(_last_attempt(current_user.id)):
        return jsonify({"error": "wait"}), 429   # checked on the server, not only by the hidden button
    try:
        answers = json.loads(request.form.get("answers", "[]"))
        spoken = json.loads(request.form.get("tasks", "[]"))
    except ValueError:
        abort(400)
    answers = [a if isinstance(a, int) else None for a in answers][: len(QUESTIONS)]
    quiz_pct, correct = score_quiz(answers)
    details, scores, audio = [], [], []
    for i, task in enumerate(TASKS):
        item = spoken[i] if i < len(spoken) and isinstance(spoken[i], dict) else {}
        transcript = str(item.get("transcript", ""))[:4000]
        seconds = min(int(item.get("seconds") or 0), 180)
        result = score_speaking(transcript, seconds, task["target"])
        details.append({"task": i, "transcript": transcript, "seconds": seconds, **result})
        if transcript.strip():
            scores.append(result["score"])
        stored = ""
        f = request.files.get(f"audio_{i}")
        if f and f.filename:
            try:
                stored = save_upload(f) or ""
            except ValueError:
                stored = ""
        audio.append(stored)  # keep positions aligned with tasks
    speaking_pct = round(sum(scores) / len(TASKS)) if scores else 0
    # Without any transcript (browser without speech recognition) the level comes from the quiz,
    # and the recordings wait for a trainer.
    total = round(quiz_pct * 0.5 + speaking_pct * 0.5) if scores else quiz_pct
    attempt = PlacementAttempt(user_id=current_user.id, quiz_score=quiz_pct, speaking_score=speaking_pct, total=total,
                               suggested_level=level_for(total), details=json.dumps({"correct": correct, "tasks": details,
                                                                                      "speech_recognised": bool(scores)}),
                               audio_files=",".join(audio))
    db.session.add(attempt)
    db.session.flush()
    for staff in User.query.join(Role).filter(Role.name.in_(("super_admin", "admin", "trainer"))):
        notify(staff.id, "notif.placement", url_for("admin.placements"), name=current_user.full_name, name_ar=current_user.full_name)
    db.session.commit()
    return jsonify({"ok": True, "redirect": url_for("placement.result", attempt_id=attempt.id)})


def _attempt_for_viewer(attempt_id):
    a = db.get_or_404(PlacementAttempt, attempt_id)
    if a.user_id != current_user.id and not current_user.has_role("super_admin", "admin", "trainer"):
        abort(403)
    return a


@bp.route("/result/<int:attempt_id>")
@login_required
def result(attempt_id):
    a = _attempt_for_viewer(attempt_id)
    from .scoring import RUBRIC, weights_for
    d = json.loads(a.details or "{}")
    from .plan import build_plan
    return render_template("placement/result.html", a=a, d=d, tasks=TASKS, rubric=RUBRIC,
                           w=weights_for(bool(d.get("speech_recognised"))), plan=build_plan(a))


@bp.route("/audio/<int:attempt_id>/<int:n>")
@login_required
def audio(attempt_id, n):
    a = _attempt_for_viewer(attempt_id)
    files = a.audio_list()
    if n >= len(files) or not files[n]:
        abort(404)
    return send_from_directory(current_app.config["UPLOAD_FOLDER"], files[n])
