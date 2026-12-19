"""Practice with the speaking coach as part of a challenge (a course challenge in Tower 1, or a free one in Tower 2).

The admin / trainer sets Challenge.coach_minutes. The member presses Start, talks with the coach until her minutes
are up (counted on the server, the page only shows the clock), and then:
- the conversation is sent to the trainer straight away (ChallengeEntry.coach_transcript + a notification),
- the challenge counts as finished, so her real coach minutes go into her practice hours (journey.py, same method as
  every other finished challenge) and points / badges follow,
- she sees how far she is in the course and, once every task of the course is done, her personal achievement level
  (app/achievement.py).
Free practice with the coach (coach/routes.py) has no limit at all."""
from datetime import timedelta

from flask import render_template, request, jsonify, abort, redirect, url_for, flash
from flask_login import current_user

from ..decorators import member_access_required
from ..extensions import db, limiter
from ..i18n import translate as t
from ..models import ChallengeEntry, CoachMessage
from ..models.base import utcnow
from ..services import notify
from .engine import reply, completion, ai_enabled
from .routes import bp, _get_today

GRACE_SECONDS = 20          # a reply typed in the last seconds still counts (slow networks)
MAX_COACH_MINUTES = 60
COACH_CHOICES = [3, 5, 7, 10, 15, 20, 30]   # offered in the admin form (any 1..60 is accepted)


def _challenge(challenge_id):
    from ..learning.challenges import _visible
    c = _visible(current_user).filter_by(id=challenge_id).first()
    if not c or not c.coach_minutes:
        abort(404)
    return c


def _sid(entry):
    return f"ch{entry.id}"


def _messages(entry):
    return CoachMessage.query.filter_by(user_id=entry.user_id, challenge_session_id=_sid(entry)).order_by(CoachMessage.id).all()


def seconds_left(entry, now=None):
    if not entry or not entry.coach_running:
        return 0
    limit = (entry.challenge.coach_minutes or 0) * 60
    used = ((now or utcnow()) - entry.coach_started_at).total_seconds()
    return max(0, int(limit - used))


def transcript(msgs, name):
    lines = [f"{name if m.role == 'member' else 'Coach'}: {m.body}" for m in msgs]
    return "\n".join(lines)[:20000]


def finalize(entry, now=None):
    """Her coach time is over (or she pressed Finish): count it, send the conversation, finish the challenge.
    Returns True when the challenge was finished now. With no answer at all, the start is undone instead so she
    can try again. Does not commit."""
    if not entry.coach_running:
        return False
    now = now or utcnow()
    c = entry.challenge
    msgs = _messages(entry)
    mine = [m for m in msgs if m.role == "member"]
    if not mine:
        entry.coach_started_at = None
        return False
    used = (now - entry.coach_started_at).total_seconds()
    entry.coach_seconds = int(max(60, min(used, c.coach_minutes * 60)))
    entry.coach_transcript = transcript(msgs, entry.user.full_name or "Member")
    first_time = not entry.finished
    if entry.status != "reviewed":
        entry.status = "done"
    entry.done_at = entry.done_at or now
    db.session.flush()
    if first_time:
        from ..journey import award_badges
        award_badges(entry.user)
    if c.trainer_id and c.trainer_id != entry.user_id:
        notify(c.trainer_id, "notif.challenge_entry", url_for("learning.challenge", challenge_id=c.id) + f"#entry-{entry.id}",
               name=entry.user.full_name, title=c.title_en, title_ar=c.title_ar)
    return first_time


def finalize_expired(challenge=None):
    """Coach sessions whose time ran out while the member had left the page: finish them now (called when the
    challenge page or the coach opens, so the trainer gets them without waiting for the member to come back)."""
    cutoff = utcnow() - timedelta(seconds=GRACE_SECONDS)
    q = ChallengeEntry.query.filter(ChallengeEntry.coach_started_at.isnot(None), ChallengeEntry.coach_seconds.is_(None))
    if challenge is not None:
        q = q.filter(ChallengeEntry.challenge_id == challenge.id)
    changed = False
    for e in q.all():
        mins = e.challenge.coach_minutes or 0
        if e.coach_started_at + timedelta(minutes=mins) <= cutoff:
            finalize(e)
            changed = True
    if changed:
        db.session.commit()


@bp.route("/learning/challenges/<int:challenge_id>/coach/start", methods=["POST"])
@member_access_required
def challenge_start(challenge_id):
    c = _challenge(challenge_id)      # (CSRF is checked for every POST by CSRFProtect)
    if c.state() != "running":
        flash(t("ch.flash_ended") if c.state() == "ended" else t("ch.flash_soon"), "info")
        return redirect(url_for("learning.challenge", challenge_id=c.id))
    e = ChallengeEntry.query.filter_by(challenge_id=c.id, user_id=current_user.id).first()
    if not e:
        e = ChallengeEntry(challenge_id=c.id, user_id=current_user.id, status="joined")
        db.session.add(e)
    if e.coach_seconds is not None:
        flash(t("coach.already_sent"), "info")
        return redirect(url_for("learning.challenge", challenge_id=c.id) + "#coach")
    if not e.coach_running:
        e.coach_started_at = utcnow()
    db.session.commit()
    return redirect(url_for("coach.challenge_page", challenge_id=c.id))


@bp.route("/learning/challenges/<int:challenge_id>/coach")
@member_access_required
def challenge_page(challenge_id):
    c = _challenge(challenge_id)
    finalize_expired(c)
    e = ChallengeEntry.query.filter_by(challenge_id=c.id, user_id=current_user.id).first()
    if not e or not e.coach_running:
        return redirect(url_for("learning.challenge", challenge_id=c.id) + "#coach")
    msgs = _messages(e)
    return render_template("coach/page.html", cc=c, entry=e, program=c.program, msgs=msgs, state=completion(msgs),
                           challenge_en=c.title_en, challenge_ar=c.title_ar, streak=0, today=_get_today(),
                           ai=ai_enabled(),
                           seconds_left=seconds_left(e))


@bp.route("/learning/challenges/<int:challenge_id>/coach/message", methods=["POST"])
@member_access_required
@limiter.limit("20 per minute")
def challenge_message(challenge_id):
    c = _challenge(challenge_id)
    e = ChallengeEntry.query.filter_by(challenge_id=c.id, user_id=current_user.id).first()
    if not e or not e.coach_running:
        return jsonify({"error": t("coach.already_sent"), "time_up": True}), 409
    data = request.get_json(silent=True) or {}
    text = (data.get("text") or "").strip()[:1200]
    if not text:
        abort(400)
    if seconds_left(e) <= 0 and (utcnow() - e.coach_started_at).total_seconds() > c.coach_minutes * 60 + GRACE_SECONDS:
        return jsonify({"reply": t("coach.time_up"), "tip": "", "ai": False, "time_up": True, "turns": 0, "words": 0,
                        "done": True, "just_done": False, "streak": 0})
    history = _messages(e)
    last = [m for m in history if m.role == "member"]
    if last and last[-1].body == text:      # the same answer sent twice (double tap / retry)
        st = completion(history)
        return jsonify({"reply": "", "tip": "", "ai": False, "turns": st["turns"], "words": st["words"],
                        "done": False, "just_done": False, "streak": 0, "left": seconds_left(e)})
    task = " ".join(x for x in (c.title_en, c.task_en or c.description_en or "") if x)[:600]
    level = (current_user.profile.english_level if current_user.profile else None) or c.level or "B1-B2"
    answer, tip, used_ai = reply(level, task, [], history, text)
    today = _get_today()
    for role, body, extra in (("member", text, {"spoken": bool(data.get("spoken"))}), ("coach", answer, {"tip": tip or None})):
        db.session.add(CoachMessage(user_id=current_user.id, program_id=c.program_id, day=today,
                                    challenge_session_id=_sid(e), completed=False, role=role, body=body, **extra))
    db.session.commit()
    st = completion(_messages(e))
    return jsonify({"reply": answer, "tip": tip, "ai": used_ai, "turns": st["turns"], "words": st["words"],
                    "done": False, "just_done": False, "streak": 0, "left": seconds_left(e)})


@bp.route("/learning/challenges/<int:challenge_id>/coach/finish", methods=["POST"])
@member_access_required
def challenge_finish(challenge_id):
    """Time is up (the page calls this by itself) or she pressed "Finish and send now"."""
    c = _challenge(challenge_id)
    e = ChallengeEntry.query.filter_by(challenge_id=c.id, user_id=current_user.id).first()
    first = finalize(e) if e else False
    db.session.commit()
    nxt = url_for("learning.challenge", challenge_id=c.id) + "#coach"
    if e and e.coach_seconds is not None:
        flash(t("coach.sent", minutes=e.practice_minutes()), "success")
        if first:
            from ..points import setting
            if setting("points_challenge"):
                flash(t("pts.earned", n=setting("points_challenge")), "success")
    elif e:
        flash(t("coach.nothing_sent"), "info")
    if request.accept_mimetypes.best == "application/json" or request.headers.get("Accept") == "application/json":
        return jsonify({"ok": True, "next": nxt})
    return redirect(nxt)
