import json
from datetime import timedelta

from flask import Blueprint, render_template, request, jsonify, abort, url_for, current_app, send_from_directory, session
from flask_login import login_required, current_user

from ..extensions import db, limiter
from ..models import PlacementAttempt, User, Role
from ..models.base import utcnow
from ..services import notify
from ..uploads import save_upload
from .scoring import TASKS, score_speaking, level_for
from .bank import BANK, FORM, TASK_BANK, TASK_BY_ID, draw_form, draw_tasks, client_questions, score_served

bp = Blueprint("placement", __name__)

# A member may take the test again after this many days, so a new level reflects real progress.
RETAKE_DAYS = 30


def _last_attempt(user_id):
    return (PlacementAttempt.query.filter_by(user_id=user_id)
            .order_by(PlacementAttempt.created_at.desc()).first())


# Early retake for committed members: they may measure their progress before the 30 days are up when they hold
# both the "Consistency champion" and "Active participant" badges AND have kept practising in the voice rooms since
# their last test. A short minimum gap keeps the test meaningful.
EARLY_BADGES = ("consistency_champion", "active_participant")
EARLY_VOICE_MINUTES = 300    # voice-room practice since her last test (5 hours)
EARLY_MIN_DAYS = 7


def early_retake(user, last):
    """How close she is to an early retake: {ok, badges: {code: bool}, voice, voice_need, days, days_need}."""
    from datetime import timedelta
    from sqlalchemy import func
    from ..models import MemberAchievement, Achievement, VoiceSession
    from ..models.base import utcnow
    cfg = current_app.config
    voice_need = int(cfg.get("PLACEMENT_EARLY_VOICE_MINUTES", EARLY_VOICE_MINUTES))
    days_need = int(cfg.get("PLACEMENT_EARLY_MIN_DAYS", EARLY_MIN_DAYS))
    owned = {c for (c,) in db.session.query(Achievement.code).join(MemberAchievement, MemberAchievement.achievement_id == Achievement.id)
             .filter(MemberAchievement.user_id == user.id, Achievement.code.in_(EARLY_BADGES))}
    badges = {c: c in owned for c in EARLY_BADGES}
    since = last.created_at if last else utcnow() - timedelta(days=36500)
    voice = int((db.session.query(func.coalesce(func.sum(VoiceSession.seconds), 0))
                 .filter(VoiceSession.user_id == user.id, VoiceSession.started_at >= since).scalar() or 0) // 60)
    days = (utcnow() - since).days if last else days_need
    ok = all(badges.values()) and voice >= voice_need and days >= days_need
    return {"ok": ok, "badges": badges, "voice": voice, "voice_need": voice_need, "voice_pct": min(100, round(voice / voice_need * 100)) if voice_need else 100,
            "days": days, "days_need": days_need, "early_from": since + timedelta(days=days_need)}


def _early_badge_names():
    from ..models import Achievement
    found = {a.code: a for a in Achievement.query.filter(Achievement.code.in_(EARLY_BADGES))}
    return [(c, found.get(c)) for c in EARLY_BADGES]


def _next_allowed(last, early=None):
    """When she may take the test again (None = now). Staff can always test, e.g. to try it out.
    Members who qualify for an early retake (see early_retake) may test now as well."""
    from datetime import timedelta
    from ..models.base import utcnow
    if last is None or current_user.has_role("super_admin", "admin", "trainer"):
        return None
    days = int(current_app.config.get("PLACEMENT_RETAKE_DAYS", RETAKE_DAYS))
    when = last.created_at + timedelta(days=days)
    if when <= utcnow():
        return None
    early = early or early_retake(current_user, last)
    return None if early["ok"] else when


@bp.route("/")
@login_required
def test():
    last = _last_attempt(current_user.id)
    early = early_retake(current_user, last) if last and not current_user.has_role("super_admin", "admin", "trainer") else None
    wait_until = _next_allowed(last, early)
    # she is testing early only because of her practice (the 30 days are not over yet)
    early_now = bool(early and early["ok"] and last.created_at + timedelta(days=int(current_app.config.get("PLACEMENT_RETAKE_DAYS", RETAKE_DAYS))) > utcnow())
    current_level = current_user.profile.english_level if current_user.profile else None
    # A fresh mix of questions and speaking tasks every time; she avoids the ones from her last test.
    prev = json.loads(last.details or "{}") if last else {}
    served = draw_form(avoid=prev.get("qids", []))
    task_ids = draw_tasks(avoid=[t.get("tid") for t in prev.get("tasks", [])])
    session["pl_form"] = {"q": served, "t": task_ids}   # the server remembers what it served (signed cookie)
    tasks = [TASK_BY_ID[i] for i in task_ids]
    return render_template("placement/test.html", questions=client_questions(served), tasks=tasks, last=last,
                           wait_until=wait_until, current_level=current_level, early=early, early_now=early_now,
                           early_badges=_early_badge_names(),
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
    form = session.get("pl_form") or {}
    served = form.get("q") or _default_form()
    task_list = [TASK_BY_ID[i] for i in form.get("t", []) if i in TASK_BY_ID] or [TASK_BANK[lv][0] for lv in ("A2", "B1", "B2")]
    answers = [a if isinstance(a, int) else None for a in answers][: len(served)]
    quiz_pct, correct, n_questions = score_served(served, answers)
    details, scores, audio = [], [], []
    for i, task in enumerate(task_list):
        item = spoken[i] if i < len(spoken) and isinstance(spoken[i], dict) else {}
        transcript = str(item.get("transcript", ""))[:4000]
        seconds = min(int(item.get("seconds") or 0), 180)
        result = score_speaking(transcript, seconds, task["target"])
        details.append({"task": i, "tid": task["id"], "prompt": task["prompt"], "transcript": transcript, "seconds": seconds, **result})
        if transcript.strip():
            scores.append(result["score"])
        audio.append(_read_audio(request.files.get(f"audio_{i}")))  # keep positions aligned with tasks
    speaking_pct = round(sum(scores) / len(task_list)) if scores else 0
    # Without any transcript (browser without speech recognition) the level comes from the quiz,
    # and the recordings wait for a trainer.
    total = round(quiz_pct * 0.5 + speaking_pct * 0.5) if scores else quiz_pct
    attempt = PlacementAttempt(user_id=current_user.id, quiz_score=quiz_pct, speaking_score=speaking_pct, total=total,
                               suggested_level=level_for(total), details=json.dumps({"correct": correct, "n": n_questions, "qids": [q[0] for q in served], "tasks": details,
                                                                                      "speech_recognised": bool(scores)}),
                               audio_files="")
    db.session.add(attempt)
    db.session.flush()
    # Recordings go into the database (the server's own disk is wiped on every restart).
    from ..models import PlacementAudio
    markers = []
    for n, item in enumerate(audio):
        if item:
            db.session.add(PlacementAudio(attempt_id=attempt.id, n=n, mime=item[0], data=item[1]))
            markers.append(f"db:{n}")
        else:
            markers.append("")
    attempt.audio_files = ",".join(markers)
    session.pop("pl_form", None)
    for staff in User.query.join(Role).filter(Role.name.in_(("super_admin", "admin", "trainer"))):
        notify(staff.id, "notif.placement", url_for("admin.placements"), name=current_user.full_name, name_ar=current_user.full_name)
    db.session.commit()
    return jsonify({"ok": True, "redirect": url_for("placement.result", attempt_id=attempt.id)})


AUDIO_TYPES = {"webm": "audio/webm", "ogg": "audio/ogg", "mp4": "audio/mp4", "m4a": "audio/mp4", "mp3": "audio/mpeg",
               "wav": "audio/wav", "aac": "audio/aac"}
MAX_AUDIO_BYTES = 4 * 1024 * 1024   # a 90-second answer is about 0.35 MB; this leaves plenty of room


def _read_audio(f):
    """Return (mime, bytes) for an uploaded recording, or None if missing/too big/not audio."""
    if not f or not f.filename:
        return None
    ext = f.filename.rsplit(".", 1)[-1].lower() if "." in f.filename else ""
    mime = AUDIO_TYPES.get(ext)
    if not mime:
        return None
    data = f.read(MAX_AUDIO_BYTES + 1)
    if not data or len(data) > MAX_AUDIO_BYTES:
        return None
    return mime, data


def _default_form():
    """Used only if the served set was lost (e.g. cookies cleared): the first items of each level, unshuffled."""
    served = []
    for lv, n in FORM:
        for q in [q for q in BANK if q["lv"] == lv][:n]:
            served.append([q["id"], list(range(len(q["o"])))])
    return served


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
    if files[n].startswith("db:"):
        import io
        from flask import send_file
        from ..models import PlacementAudio
        rec = PlacementAudio.query.filter_by(attempt_id=a.id, n=n).first_or_404()
        ext = {v: k for k, v in AUDIO_TYPES.items()}.get(rec.mime, "webm")
        # conditional=True answers "Range" requests, which Safari/iPhone needs to play audio
        resp = send_file(io.BytesIO(rec.data), mimetype=rec.mime, conditional=True, etag=f"pa{rec.id}",
                         download_name=f"placement-{a.id}-task{n + 1}.{ext}", as_attachment=request.args.get("dl") == "1",
                         last_modified=rec.created_at)
        resp.headers["Cache-Control"] = "private, max-age=3600"
        return resp
    # older attempts saved on disk (may be gone after a restart on the free plan)
    import os
    if not os.path.exists(os.path.join(current_app.config["UPLOAD_FOLDER"], files[n])):
        abort(404)
    return send_from_directory(current_app.config["UPLOAD_FOLDER"], files[n])
