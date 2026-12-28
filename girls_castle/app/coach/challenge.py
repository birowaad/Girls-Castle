"""Practice with the speaking coach as part of a challenge (a course task in Tower 1, or a free challenge in Tower 2).

The admin / trainer sets Challenge.coach_minutes: the GOAL (2-5 minutes is usual), not a limit. The member presses
Start and talks with the coach; there is no cap on replies. As soon as she reaches the goal (counted on the server) or
she ends the conversation earlier with at least one answer:
- the challenge counts as finished (her achievement): points, badges, practice hours, "today's achievements",
- the conversation is sent to the trainer (ChallengeEntry.coach_transcript + a notification),
- she sees a congratulation screen and chooses to keep talking or to end.
When she ends (or leaves the chat idle for IDLE_CLOSE), her real minutes are counted, up to MAX_SESSION_MINUTES, and the
transcript the trainer sees is brought up to date. Free practice with the coach (coach/routes.py) has no limit at all."""
from datetime import timedelta

from flask import render_template, request, jsonify, abort, redirect, url_for, flash
from flask_login import current_user

from ..decorators import member_access_required
from ..extensions import db, limiter
from ..i18n import translate as t
from ..models import ChallengeEntry, CoachMessage
from ..models.base import utcnow
from ..services import notify
from .engine import reply, completion, ai_enabled, resent_reply
from .routes import MAX_ANSWER, bp, _get_today, _voice

GRACE_SECONDS = 20          # a reply typed in the last seconds still counts (slow networks)
MAX_COACH_MINUTES = 60      # the goal the admin may set
MAX_SESSION_MINUTES = 60    # one coach session never counts for more than this
IDLE_CLOSE = timedelta(minutes=10)   # a conversation left alone this long after the goal is closed by itself
COACH_CHOICES = [2, 3, 4, 5, 7, 10, 15]  # offered in the admin form (any 1..60 is accepted)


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


def _goal(entry):
    return (entry.challenge.coach_minutes or 0) * 60


def seconds_left(entry, now=None):
    """Seconds until she reaches the coach goal (0 once reached, or when no session is running)."""
    if not entry or not entry.coach_running or entry.coach_achieved:
        return 0
    used = ((now or utcnow()) - entry.coach_started_at).total_seconds()
    return max(0, int(_goal(entry) - used))


def transcript(msgs, name):
    lines = [f"{name if m.role == 'member' else 'Coach'}: {m.body}" for m in msgs]
    return "\n".join(lines)[:20000]


def _counted(entry, until):
    used = (until - entry.coach_started_at).total_seconds()
    return int(max(60, min(used, MAX_SESSION_MINUTES * 60)))


def achieve(entry, now=None, until=None):
    """She reached the goal (or ended early with at least one answer): finish the challenge, send the conversation.
    Returns True when the challenge was finished now (first time). Does not commit and does not close the session."""
    if not entry or not entry.coach_running or entry.coach_achieved:
        return False
    now = now or utcnow()
    msgs = _messages(entry)
    if not any(m.role == "member" for m in msgs):
        return False
    c = entry.challenge
    entry.coach_seconds = _counted(entry, until or now)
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


def close(entry, now=None, until=None):
    """She ends the conversation. Before the goal with at least one answer it still counts (achieve); with no answer
    at all the start is undone so she can try again. Returns True when the challenge was finished now. No commit."""
    if not entry or not entry.coach_running:
        return False
    now = now or utcnow()
    until = until or now
    first = achieve(entry, now, until) if not entry.coach_achieved else False
    if not entry.coach_achieved:
        entry.coach_started_at = None
        return False
    entry.coach_seconds = max(entry.coach_seconds or 0, _counted(entry, until))
    entry.coach_transcript = transcript(_messages(entry), entry.user.full_name or "Member")
    entry.coach_closed_at = now
    return first


finalize = close    # older name, kept for callers


def _last_answer(entry):
    m = (CoachMessage.query.filter_by(user_id=entry.user_id, challenge_session_id=_sid(entry), role="member")
         .order_by(CoachMessage.id.desc()).first())
    return m.created_at if m else None


def finalize_expired(challenge=None, now=None):
    """Coach sessions she walked away from (called when the challenge page or the coach opens, so the trainer gets
    them without waiting for the member to come back):
    - goal time passed with at least one answer -> the achievement counts now (the goal minutes, or more if she
      kept talking), and the session is closed once it has been idle for IDLE_CLOSE;
    - nothing said and the goal passed long ago -> the start is undone."""
    now = now or utcnow()
    q = ChallengeEntry.query.filter(ChallengeEntry.coach_started_at.isnot(None), ChallengeEntry.coach_closed_at.is_(None))
    if challenge is not None:
        q = q.filter(ChallengeEntry.challenge_id == challenge.id)
    changed = False
    for e in q.all():
        goal_at = e.coach_started_at + timedelta(seconds=_goal(e))
        last = _last_answer(e)
        if last is None:
            if goal_at + IDLE_CLOSE <= now:
                e.coach_started_at = None
                changed = True
            continue
        active_until = max(goal_at, last) if goal_at <= now else last
        if not e.coach_achieved and goal_at + timedelta(seconds=GRACE_SECONDS) <= now:
            achieve(e, now, until=min(active_until, now))
            changed = True
        if e.coach_achieved and active_until + IDLE_CLOSE <= now:
            close(e, now, until=active_until)
            changed = True
    if changed:
        db.session.commit()


def _done_payload(entry):
    """What the congratulation screen in the chat shows."""
    from ..achievement import today_done
    return {"achieved": True, "minutes": entry.practice_minutes(), "today": len(today_done(current_user)),
            "summary_url": url_for("courses.well_done", challenge=entry.challenge_id)}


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
    if e.coach_seconds is not None and not e.coach_running:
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
    from .voice import on_for
    msgs = _messages(e)
    return render_template("coach/page.html", cc=c, entry=e, program=c.program, msgs=msgs, state=completion(msgs),
                           challenge_en=c.title_en, challenge_ar=c.title_ar, streak=0, today=_get_today(),
                           server_voice=on_for(current_user), ai=ai_enabled(), seconds_left=seconds_left(e), achieved=e.coach_achieved,
                           image_url=url_for("learning.challenge_image", challenge_id=c.id) if c.image_key else None)


@bp.route("/learning/challenges/<int:challenge_id>/coach/message", methods=["POST"])
@member_access_required
@limiter.limit("20 per minute")
def challenge_message(challenge_id):
    c = _challenge(challenge_id)
    e = ChallengeEntry.query.filter_by(challenge_id=c.id, user_id=current_user.id).first()
    if not e or not e.coach_running:
        return jsonify({"error": t("coach.already_sent"), "time_up": True}), 409
    data = request.get_json(silent=True) or {}
    text = (data.get("text") or "").strip()[:MAX_ANSWER]
    if not text:
        abort(400)
    now = utcnow()
    if (now - e.coach_started_at).total_seconds() > MAX_SESSION_MINUTES * 60 + GRACE_SECONDS:
        close(e, now, until=e.coach_started_at + timedelta(minutes=MAX_SESSION_MINUTES))
        db.session.commit()
        return jsonify({"reply": t("coach.session_max", n=MAX_SESSION_MINUTES), "tip": "", "ai": False, "time_up": True,
                        "turns": 0, "words": 0, "done": True, "just_done": False, "streak": 0})
    history = _messages(e)
    again = resent_reply(history, text, now)
    if again is not None:
        st = completion(history)
        return jsonify({"reply": again, "tip": "", "ai": False, "turns": st["turns"], "words": st["words"],
                        "done": False, "just_done": False, "streak": 0, "left": seconds_left(e),
                        "voice": _voice(history[-1]) if again else []})
    task = " ".join(x for x in (c.title_en, c.task_en or c.description_en or "") if x)[:600]
    if c.image_key:
        task += " (The member is looking at a picture shown with this task and describes it; ask about what she sees.)"
    level = (current_user.profile.english_level if current_user.profile else None) or c.level or "B1-B2"
    answer, tip, used_ai = reply(level, task, [], history, text, minutes=(now - e.coach_started_at).total_seconds() / 60,
                                 opening=t("coach.hello_challenge", name=current_user.first_name))
    today = _get_today()
    for role, body, extra in (("member", text, {"spoken": bool(data.get("spoken"))}), ("coach", answer, {"tip": tip or None})):
        db.session.add(CoachMessage(user_id=current_user.id, program_id=c.program_id, day=today,
                                    challenge_session_id=_sid(e), completed=False, role=role, body=body, **extra))
        db.session.flush()
    db.session.flush()
    out = {}
    if not e.coach_achieved and seconds_left(e, now) <= 0:
        first = achieve(e, now)
        out = _done_payload(e)
        out["points"] = _challenge_points() if first else 0
    db.session.commit()
    msgs = _messages(e)
    st = completion(msgs)
    out.update({"reply": answer, "tip": tip, "ai": used_ai, "turns": st["turns"], "words": st["words"],
                "done": False, "just_done": False, "streak": 0, "left": seconds_left(e), "voice": _voice(msgs[-1])})
    return jsonify(out)


def _challenge_points():
    from ..points import setting
    return setting("points_challenge") or 0


@bp.route("/learning/challenges/<int:challenge_id>/coach/goal", methods=["POST"])
@member_access_required
def challenge_goal(challenge_id):
    """The page's clock reached the goal: count the achievement now (if she has said something), keep the chat open."""
    c = _challenge(challenge_id)
    e = ChallengeEntry.query.filter_by(challenge_id=c.id, user_id=current_user.id).first()
    if not e or not e.coach_running:
        return jsonify({"achieved": bool(e and e.coach_achieved), "closed": True})
    if e.coach_achieved:
        return jsonify(_done_payload(e))
    if seconds_left(e) > GRACE_SECONDS:
        return jsonify({"achieved": False, "left": seconds_left(e)})
    first = achieve(e)
    db.session.commit()
    if not e.coach_achieved:
        return jsonify({"achieved": False, "left": 0, "need_answer": True})
    out = _done_payload(e)
    out["points"] = _challenge_points() if first else 0
    return jsonify(out)


@bp.route("/learning/challenges/<int:challenge_id>/coach/finish", methods=["POST"])
@member_access_required
def challenge_finish(challenge_id):
    """She pressed "End the conversation" (before or after the goal)."""
    c = _challenge(challenge_id)
    e = ChallengeEntry.query.filter_by(challenge_id=c.id, user_id=current_user.id).first()
    first = close(e) if e else False
    db.session.commit()
    nxt = url_for("learning.challenge", challenge_id=c.id) + "#coach"
    if e and e.coach_achieved:
        nxt = url_for("courses.well_done", challenge=c.id)
        flash(t("coach.sent", minutes=e.practice_minutes()), "success")
        if first and _challenge_points():
            flash(t("pts.earned", n=_challenge_points()), "success")
    elif e:
        flash(t("coach.nothing_sent"), "info")
    if request.accept_mimetypes.best == "application/json" or request.headers.get("Accept") == "application/json":
        return jsonify({"ok": True, "next": nxt})
    return redirect(nxt)
