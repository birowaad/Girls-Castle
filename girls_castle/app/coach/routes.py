from datetime import date, timedelta

from flask import Blueprint, render_template, request, jsonify, abort, current_app, redirect, url_for, flash
from flask_login import current_user

from ..decorators import member_access_required
from ..extensions import db, limiter
from ..i18n import translate as t, get_locale
from ..models import Program, DailyChallenge, CoachMessage, ProgressRecord
from ..services import check_achievements
from ..courses.routes import can_view_course
from .engine import bank_for, completion, reply

bp = Blueprint("coach", __name__)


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
    n, d = 0, date.today()
    if d.isoformat() not in days:
        d -= timedelta(days=1)
    while d.isoformat() in days:
        n += 1
        d -= timedelta(days=1)
    return n


def _today(program):
    return (CoachMessage.query.filter_by(user_id=current_user.id, program_id=program.id if program else None, day=date.today())
            .order_by(CoachMessage.id).all())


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
    en, ar, _ = challenge_for(program, date.today())
    msgs = _today(program)
    return render_template("coach/page.html", program=program, challenge_en=en, challenge_ar=ar, msgs=msgs,
                           state=completion(msgs), streak=_streak(current_user.id),
                           ai=bool(current_app.config.get("OPENROUTER_API_KEY")))


@bp.route("/coach/message", methods=["POST"])
@bp.route("/courses/<slug>/coach/message", methods=["POST"])
@member_access_required
@limiter.limit("20 per minute")
def message(slug=None):
    program = _program(slug)
    data = request.get_json(silent=True) or {}
    text = (data.get("text") or "").strip()[:1200]
    if not text:
        abort(400)
    today = date.today()
    history = _today(program)
    if sum(1 for m in history if m.role == "member") >= current_app.config["COACH_DAILY_LIMIT"]:
        return jsonify({"error": t("coach.limit")}), 429
    if completion(history)["done"]:
        state = completion(history)
        return jsonify({"reply": t("coach.done"), "tip": "", "ai": False,
                        "turns": state["turns"], "words": state["words"],
                        "done": True, "just_done": False,
                        "streak": _streak(current_user.id)})
    en, _, qs = challenge_for(program, today)
    level = current_user.profile.english_level if current_user.profile else "B1-B2"
    answer, tip, used_ai = reply(level, en, qs, history, text)
    was_done = completion(history)["done"]
    already = ProgressRecord.query.filter_by(user_id=current_user.id, note=f"Daily challenge {today.isoformat()}").first()
    pid = program.id if program else None
    db.session.add(CoachMessage(user_id=current_user.id, program_id=pid, day=today, role="member",
                                body=text, spoken=bool(data.get("spoken"))))
    db.session.add(CoachMessage(user_id=current_user.id, program_id=pid, day=today, role="coach",
                                body=answer, tip=tip or None))
    db.session.flush()
    state = completion(_today(program))
    just_done = state["done"] and not was_done and not already
    if just_done:
        db.session.add(ProgressRecord(user_id=current_user.id, kind="speaking", note=f"Daily challenge {today.isoformat()}"))
        db.session.flush()
        check_achievements(current_user)
    db.session.commit()
    return jsonify({"reply": answer, "tip": tip, "ai": used_ai, "turns": state["turns"], "words": state["words"],
                    "done": state["done"], "just_done": just_done, "streak": _streak(current_user.id)})
