import json
from datetime import timedelta

from flask import Blueprint, render_template, request, jsonify, abort, url_for, current_app, send_from_directory, flash, redirect
from flask_login import login_required, current_user

from ..extensions import db, limiter
from ..forms import ConfirmForm
from ..i18n import translate as t
from ..models import PlacementAttempt, User, Role
from ..models.base import utcnow
from ..services import notify
from ..uploads import save_upload
from . import analyse
from .bank import MAX_TASKS, TASK_BY_ID, audio_name, draw_tasks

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


def paid_retake(user_id, last):
    """She already paid castle points for a retake after her last test (and has not used it yet)."""
    from ..models import PointSpend
    if last is None:
        return False
    return PointSpend.query.filter(PointSpend.user_id == user_id, PointSpend.reason == "placement_retake",
                                   PointSpend.created_at >= last.created_at).first() is not None


def no_level(last):
    """The answers were heard but no level could be estimated. Nobody reviews tests by hand (Abeer, 2026-12-29: the
    result is automatic only), so she is offered the test again instead of waiting."""
    return not last.level_known and json.loads(last.details or "{}").get("state") != "working"


def _next_allowed(last, early=None):
    """When she may take the test again (None = now). The first test is free. Staff can always test, e.g. to try
    it out. A retake is free once the 30 days are over; before that she may retake by paying castle points
    (see unlock), or for free if she qualifies for an early retake by practising (see early_retake)."""
    from datetime import timedelta
    from ..models.base import utcnow
    if last is None or current_user.has_role("super_admin", "admin", "trainer"):
        return None
    if no_level(last):          # the test gave her nothing: she may try again at once
        return None
    days = int(current_app.config.get("PLACEMENT_RETAKE_DAYS", RETAKE_DAYS))
    when = last.created_at + timedelta(days=days)
    if when <= utcnow() or paid_retake(current_user.id, last):
        return None
    early = early or early_retake(current_user, last)
    return None if early["ok"] else when


def retake_offer(user, last, wait_until):
    """The points offer shown while she waits: {cost, balance, enough, missing}, or None when she needn't pay."""
    if not wait_until or last is None:
        return None
    from ..points import setting, balance
    cost = setting("placement_retake_points")
    have = balance(user)["balance"]
    return {"cost": cost, "balance": have, "enough": have >= cost, "missing": max(0, cost - have)}


def _for_page(task):
    """One step as the page needs it."""
    out = {k: task.get(k) for k in ("id", "type", "max", "prompt", "ar", "en", "start", "alt_ar", "alt_en")}
    out["audio"] = url_for("static", filename=f"audio/placement/{audio_name(task)}.mp3")
    if task.get("img"):
        out["img"] = url_for("static", filename=f"images/placement/{task['img']}.webp")
    return out


@bp.route("/")
def test():
    from ..coach.voice import healthy
    if not current_user.is_authenticated:       # the same test on its own page, no account needed
        return redirect(url_for("level.test", **{k: request.args[k] for k in ("ref", "utm_source", "lang") if k in request.args}))
    last = _last_attempt(current_user.id)
    early = early_retake(current_user, last) if last and not current_user.has_role("super_admin", "admin", "trainer") else None
    wait_until = _next_allowed(last, early)
    # she is testing early only because of her practice (the 30 days are not over yet)
    early_now = bool(early and early["ok"] and last.created_at + timedelta(days=int(current_app.config.get("PLACEMENT_RETAKE_DAYS", RETAKE_DAYS))) > utcnow())
    current_level = current_user.profile.english_level if current_user.profile else None
    # A fresh set every time; she avoids what she had in her last test.
    prev = json.loads(last.details or "{}") if last else {}
    tasks = [_for_page(x) for x in draw_tasks(avoid=[x.get("tid") for x in prev.get("tasks", [])])]
    paid_now = bool(last and paid_retake(current_user.id, last) and not wait_until and not current_user.has_role("super_admin", "admin", "trainer")
                    and last.created_at + timedelta(days=int(current_app.config.get("PLACEMENT_RETAKE_DAYS", RETAKE_DAYS))) > utcnow())
    return render_template("placement/test.html", tasks=tasks, server_hears=healthy(), last=last,
                           wait_until=wait_until, current_level=current_level, early=early, early_now=early_now and not paid_now,
                           offer=retake_offer(current_user, last, wait_until), paid_now=paid_now, confirm=ConfirmForm(),
                           early_badges=_early_badge_names(),
                           retake_days=int(current_app.config.get("PLACEMENT_RETAKE_DAYS", RETAKE_DAYS)))


@bp.route("/unlock", methods=["POST"])
@login_required
@limiter.limit("10 per hour")
def unlock():
    """Retake before the month is up: pay castle points (the amount is set by the admin; no money is charged)."""
    if not ConfirmForm().validate_on_submit():
        abort(400)
    last = _last_attempt(current_user.id)
    wait_until = _next_allowed(last)
    if not wait_until:          # first test, month over, already paid, or early retake: nothing to pay
        return redirect(url_for("placement.test"))
    from ..points import setting, spend
    cost = setting("placement_retake_points")
    left = spend(current_user, cost, "placement_retake")
    if left is None:
        flash(t("pts.retake_short", need=cost), "error")
        return redirect(url_for("placement.test"))
    db.session.commit()
    flash(t("pts.retake_paid", n=cost, left=left), "success")
    return redirect(url_for("placement.test"))


def read_answers():
    """(steps, recordings) of a sent test, the same for members and guests. A recording is (mime, bytes) or None, and
    stands at the place of its step."""
    try:
        sent = json.loads(request.form.get("tasks", "[]"))
    except ValueError:
        abort(400)
    if not isinstance(sent, list):
        abort(400)
    items, audio = [], []
    for i, x in enumerate(sent[:MAX_TASKS]):
        task = TASK_BY_ID.get(str(x.get("id"))) if isinstance(x, dict) else None
        if task is None or any(task["id"] == y["tid"] for y in items):
            abort(400)
        try:
            seconds = max(0, min(int(x.get("seconds") or 0), task["max"] + 5))
        except (TypeError, ValueError):
            abort(400)
        items.append({"task": i, "tid": task["id"], "type": task["type"], "prompt": task["prompt"],
                      "transcript": str(x.get("transcript") or "").strip()[:4000], "seconds": seconds})
        audio.append(_read_audio(request.files.get(f"audio_{i}")))  # keep positions aligned with tasks
    return items, audio


@bp.route("/submit", methods=["POST"])
@login_required
@limiter.limit("5 per hour")
def submit():
    if _next_allowed(_last_attempt(current_user.id)):
        return jsonify({"error": "wait"}), 429   # checked on the server, not only by the hidden button
    items, audio = read_answers()
    if not any(audio) and not any(x["transcript"] for x in items):
        return jsonify({"error": "empty"}), 422          # nothing was recorded: her monthly test is not used up
    # The level stays open until the answers were heard (analyse.py), or until the team sets it.
    level = (current_user.profile.english_level if current_user.profile else None) or "A1-A2"
    attempt = PlacementAttempt(user_id=current_user.id, quiz_score=0, speaking_score=0, total=0, suggested_level=level,
                               details=json.dumps({"v": 2, "state": "working", "since": utcnow().isoformat(),
                                                   "speech_recognised": False, "tasks": items}),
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
    for staff in reviewers(current_user.id):
        notify(staff.id, "notif.placement", url_for("admin.placements"), name=current_user.full_name, name_ar=current_user.full_name)
    db.session.commit()
    attempt_id = attempt.id
    analyse.kick(attempt_id)
    return jsonify({"ok": True, "redirect": url_for("placement.result", attempt_id=attempt_id)})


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


def reviewers(user_id):
    """Who may review this member's test, so who is told about it: the admins and the trainers of her own batches."""
    from ..models import Batch, Enrollment, Instructor
    from ..admin.routes import SEAT_STATUSES
    own = (db.session.query(Instructor.user_id).join(Batch, Batch.instructor_id == Instructor.id)
           .join(Enrollment, Enrollment.batch_id == Batch.id)
           .filter(Enrollment.user_id == user_id, Enrollment.status.in_(SEAT_STATUSES), Instructor.user_id.isnot(None)))
    return (User.query.join(Role).filter(Role.name.in_(("super_admin", "admin"))
                                         | (Role.name == "trainer") & User.id.in_(own)).all())


def _attempt_for_viewer(attempt_id):
    a = db.get_or_404(PlacementAttempt, attempt_id)
    if a.user_id != current_user.id:       # the admins, and the trainer of her own batch
        from ..admin.routes import _can_see_placement
        if not current_user.has_role("super_admin", "admin", "trainer") or not _can_see_placement(a):
            abort(403)
    return a


def _ask_telegram(a):
    """Her own result page invites her to link the bot, so her plan reaches her on Telegram (telegram/level_plan.py)."""
    from ..telegram import level_plan
    pr = current_user.profile
    return bool(a.user_id == current_user.id and current_user.has_role("member") and level_plan.on() and pr and not pr.telegram_chat_id)


@bp.route("/result/<int:attempt_id>")
@login_required
def result(attempt_id):
    a = _attempt_for_viewer(attempt_id)
    analyse.resume(a)
    from .advice import course_for
    from .level import cefr_of
    from .plan import build_plan
    from .scoring import CRITERIA, RUBRIC, TASKS, feedback, weights_for
    d = json.loads(a.details or "{}")
    v2 = d.get("v") == 2
    strength, weak = feedback(d["criteria"]) if d.get("criteria") else (None, [])
    level = a.confirmed_level or a.suggested_level
    cefr = cefr_of(a)
    return render_template("placement/result.html" if v2 else "placement/result_old.html", a=a, d=d, tasks=TASKS, rubric=RUBRIC,
                           criteria=CRITERIA, strength=strength, weak=weak, cefr=cefr, by_id=TASK_BY_ID,
                           working=d.get("state") == "working" and a.status != "confirmed",
                           course=course_for(cefr, level) if a.level_known and a.user_id == current_user.id else None,
                           tg_ask=_ask_telegram(a), w=weights_for(d), plan=build_plan(a) if a.level_known else None)


@bp.route("/status/<int:attempt_id>")
@login_required
def status(attempt_id):
    """Asked by the result page while the answers are being heard."""
    a = _attempt_for_viewer(attempt_id)
    analyse.resume(a)
    db.session.refresh(a)
    return jsonify({"done": a.status == "confirmed" or json.loads(a.details or "{}").get("state") != "working"})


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
