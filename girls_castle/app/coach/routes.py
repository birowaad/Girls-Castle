from datetime import date, datetime, timedelta

try:
    from zoneinfo import ZoneInfo
except ImportError:  # Python < 3.9
    ZoneInfo = None

from flask import Blueprint, render_template, request, jsonify, abort, current_app, redirect, url_for, flash
from flask_login import current_user

from ..decorators import member_access_required
from ..extensions import db, limiter
from ..i18n import translate as t, get_locale
from ..models.base import utcnow
from ..models import Program, DailyChallenge, CoachMessage, ProgressRecord
from ..services import check_achievements
from ..courses.routes import can_view_course
from .engine import bank_for, completion, reply, ai_enabled, resent_reply, talk_seconds

bp = Blueprint("coach", __name__)
MAX_ANSWER = 2400        # characters in one answer: about three minutes of speaking (also maxlength in coach/page.html)


def _get_today():
    """Return the current date in the application's configured timezone."""
    tz_name = current_app.config.get("DEFAULT_TIMEZONE", "UTC")
    if ZoneInfo is not None:
        try:
            tz = ZoneInfo(tz_name)
            return datetime.now(tz).date()
        except Exception:
            pass
    return date.today()


def _session_id_for(day):
    """Unique session identifier for a day's challenge."""
    return day.isoformat()


def challenge_for(program, day):
    ch = ((DailyChallenge.query.filter_by(day=day, program_id=program.id).first() if program else None)
          or DailyChallenge.query.filter_by(day=day, program_id=None).first())
    if ch:
        qs = [q.strip() for q in (ch.questions or "").splitlines() if q.strip()]
        return ch.prompt_en, ch.prompt_ar, qs or ["Can you tell me more?", "Why?", "How did you feel?"]
    en, ar, qs = bank_for(day)
    return en, ar, qs


def _streak(user_id):
    days = {r.note[-10:] for r in ProgressRecord.query.filter(ProgressRecord.user_id == user_id,
                                                              ProgressRecord.note.like("Daily challenge %"))}
    n, d = 0, _get_today()
    if d.isoformat() not in days:
        d -= timedelta(days=1)
    while d.isoformat() in days:
        n += 1
        d -= timedelta(days=1)
    return n


def _today(program):
    """Load today's challenge messages for the current user, scoped to the active session."""
    today = _get_today()
    session_id = _session_id_for(today)
    return (CoachMessage.query.filter_by(user_id=current_user.id,
                                         program_id=program.id if program else None,
                                         day=today,
                                         challenge_session_id=session_id)
            .order_by(CoachMessage.id).all())


def _daily_record():
    return ProgressRecord.query.filter_by(user_id=current_user.id, note=f"Daily challenge {_get_today().isoformat()}").first()


def _voice(message):
    from .voice import urls_for
    return urls_for(message)


def _program(slug):
    if slug is None:
        return None
    program = Program.query.filter_by(slug=slug).first_or_404()
    if not can_view_course(program):
        abort(403)
    return program


@bp.route("/coach/")
@bp.route("/courses/<slug>/coach")
@member_access_required
def page(slug=None):
    program = Program.query.filter_by(slug=slug).first_or_404() if slug else None
    if program and not can_view_course(program):
        flash(t("course.enroll_first"), "info")
        return redirect(url_for("programs.detail", slug=slug))
    from .voice import on_for
    today = _get_today()
    en, ar, _ = challenge_for(program, today)
    msgs = _today(program)
    state = completion(msgs)
    state["done"] = state["done"] or bool(_daily_record())
    return render_template("coach/page.html", program=program, challenge_en=en, challenge_ar=ar, msgs=msgs,
                           state=state, streak=_streak(current_user.id), server_voice=on_for(current_user),
                           ai=ai_enabled(), goal_minutes=current_app.config["COACH_GOAL_MINUTES"],
                           today=today)


@bp.route("/coach/message", methods=["POST"])
@bp.route("/courses/<slug>/coach/message", methods=["POST"])
@member_access_required
@limiter.limit("20 per minute")
def message(slug=None):
    program = _program(slug)
    data = request.get_json(silent=True) or {}
    text = (data.get("text") or "").strip()[:MAX_ANSWER]
    if not text:
        abort(400)
    today = _get_today()
    session_id = _session_id_for(today)
    history = _today(program)
    limit = current_app.config.get("COACH_DAILY_LIMIT") or 0      # 0 = free practice has no limit
    if limit and sum(1 for m in history if m.role == "member") >= limit:
        return jsonify({"error": t("coach.limit")}), 429
    now = utcnow()
    already = _daily_record()
    again = resent_reply(history, text, now)
    if again is not None:
        state = completion(history)
        return jsonify({"reply": again, "tip": "", "ai": False, "turns": state["turns"], "words": state["words"],
                        "seconds": state["seconds"], "done": state["done"] or bool(already), "just_done": False,
                        "streak": _streak(current_user.id), "voice": _voice(history[-1]) if again else []})
    # Free practice: after today's goal (COACH_GOAL_MINUTES of conversation) she can keep talking as long as she likes.
    en, _, qs = challenge_for(program, today)
    level = current_user.profile.english_level if current_user.profile else "B1-B2"
    answer, tip, used_ai = reply(level, en, qs, history, text, minutes=talk_seconds(history, now) / 60,
                                 opening=t("coach.hello", name=current_user.first_name))
    pid = program.id if program else None
    db.session.add(CoachMessage(user_id=current_user.id, program_id=pid, day=today,
                                challenge_session_id=session_id, completed=False,
                                role="member", body=text, spoken=bool(data.get("spoken"))))
    said = CoachMessage(user_id=current_user.id, program_id=pid, day=today, challenge_session_id=session_id,
                        completed=False, role="coach", body=answer, tip=tip or None)
    db.session.add(said)
    db.session.flush()
    state = completion(_today(program))
    just_done = state["done"] and not already
    if just_done:
        # Mark the last coach message as completed
        last_coach = (CoachMessage.query.filter_by(user_id=current_user.id,
                                                   program_id=pid, day=today,
                                                   challenge_session_id=session_id,
                                                   role="coach")
                      .order_by(CoachMessage.id.desc()).first())
        if last_coach:
            last_coach.completed = True
        db.session.add(ProgressRecord(user_id=current_user.id, kind="speaking",
                                      note=f"Daily challenge {today.isoformat()}"))
        db.session.flush()
        check_achievements(current_user)
    db.session.commit()
    return jsonify({"reply": answer, "tip": tip, "ai": used_ai, "turns": state["turns"],
                    "words": state["words"], "seconds": state["seconds"], "done": state["done"] or bool(already),
                    "just_done": just_done, "voice": _voice(said),
                    "streak": _streak(current_user.id)})


from . import challenge  # noqa: E402,F401  (coach practice inside a challenge, limited by minutes)
from . import voice  # noqa: E402,F401  (speech recognition and the coach's voice on our server)
