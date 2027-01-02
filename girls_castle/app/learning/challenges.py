"""Member side of the weekly and monthly challenges (see models/challenge.py).

Members join a challenge, watch its lesson (a YouTube embed, loaded only when she presses play), send their task
as a short text and/or a link, and join the trainer's live practice room when one is open. Finishing a challenge
counts towards castle points and the "Challenge Champion" badge."""
from datetime import date, timedelta
from urllib.parse import urlparse

from flask import render_template, request, redirect, url_for, flash, abort
from flask_login import current_user

from ..decorators import course_access_required
from ..extensions import db, limiter
from ..forms import ConfirmForm
from ..i18n import translate as t, get_locale
from ..models import Challenge, ChallengeEntry, PracticeRoom, RoomMember, ROOM_MINUTES, LEVELS
from ..models.base import utcnow
from ..services import notify
from .routes import bp

ROOM_CHOICES = ROOM_MINUTES + [60]   # a trainer's lesson can run longer than a members' room


def is_trainer(user):
    return user.is_staff or user.has_role("trainer")


def paid_program_ids(user):
    from ..models import PAID_ENROLLMENT
    return [e.batch.program_id for e in user.enrollments if e.status in PAID_ENROLLMENT]


def _visible(user):
    """Published challenges she may open: every free one (Tower 2), plus the Tower 1 challenges of the paid
    programmes where her payment is confirmed. Trainers and admins see all, drafts included."""
    q = Challenge.query
    if not is_trainer(user):
        q = q.filter(Challenge.is_published.is_(True),
                     (Challenge.program_id.is_(None)) | (Challenge.program_id.in_(paid_program_ids(user) or [0])))
    return q


def board(user, today=None):
    """What the learning center shows: this week's and this month's challenges (her level first), with her entries."""
    today = today or date.today()
    my_level = (user.profile.english_level if user.profile else None) or LEVELS[0]
    rows = (_visible(user).filter(Challenge.is_published.is_(True), Challenge.ends_on >= today,
                                  Challenge.starts_on <= today + timedelta(days=7))
            .order_by(Challenge.starts_on, Challenge.id).all())
    rows.sort(key=lambda c: (c.level not in (None, my_level), c.starts_on > today, c.ends_on))
    mine = {e.challenge_id: e for e in ChallengeEntry.query.filter_by(user_id=user.id)}
    done = sum(1 for e in mine.values() if e.finished)
    return {"weekly": [c for c in rows if c.period == "weekly"], "monthly": [c for c in rows if c.period == "monthly"],
            "mine": mine, "done": done, "my_level": my_level, "today": today, "schedule": _schedule()}


def _schedule():
    """The fixed weekly days, shown to students (day, time, skill); trainers are not listed here."""
    from ..challenge_schedule import load_slots, time_label, DAYS_AR, DAYS_EN
    return [dict(s, day_ar=DAYS_AR[s["day"]], day_en=DAYS_EN[s["day"]], time_ar=time_label(s["time"]),
                 time_en=time_label(s["time"], ar=False)) for s in load_slots()]


def _clean_url(value):
    value = (value or "").strip()[:500]
    if not value:
        return None
    u = urlparse(value)
    return value if u.scheme in ("http", "https") and u.netloc else False


def _get(challenge_id):
    c = _visible(current_user).filter(Challenge.id == challenge_id).first()
    if not c:
        abort(404)
    return c


def _entry(c, create=False):
    e = ChallengeEntry.query.filter_by(challenge_id=c.id, user_id=current_user.id).first()
    if not e and create:
        e = ChallengeEntry(challenge_id=c.id, user_id=current_user.id, status="joined")
        db.session.add(e)
    return e


@bp.route("/challenges/<int:challenge_id>")
@course_access_required
def challenge(challenge_id):
    c = _get(challenge_id)
    coach_left = 0
    if c.coach_minutes:
        from ..coach.challenge import finalize_expired, seconds_left
        finalize_expired(c)          # coach time that ran out while she was away is sent to the trainer now
        coach_left = seconds_left(_entry(c))
    entry = _entry(c)
    teacher = is_trainer(current_user)
    finished = [e for e in c.entries if e.finished]
    if teacher and c.program:           # a course's challenge: a trainer reads the answers of her own students only
        from ..admin.routes import _can_see_work
        finished = [e for e in finished if _can_see_work(c.program, e.user_id)]
    progress = None
    if c.program_id and not teacher:
        from ..achievement import course_progress
        progress = course_progress(current_user, c.program_id)
    from ..cheers import of
    return render_template("learning/challenge.html", c=c, entry=entry, cheers=of(entry), teacher=teacher, today=date.today(),
                           finished=finished, room=c.live_room(), room_minutes=ROOM_CHOICES, confirm=ConfirmForm(),
                           progress=progress, coach_left=coach_left)


@bp.route("/challenges/<int:challenge_id>/image")
@course_access_required
def challenge_image(challenge_id):
    """The task picture (e.g. picture description), for members who can see the challenge and for staff."""
    from ..uploads import serve_upload
    c = _get(challenge_id)
    if not c.image_key:
        abort(404)
    resp = serve_upload(c.image_key, as_attachment=False)
    resp.headers["Cache-Control"] = "private, max-age=86400"
    return resp


@bp.route("/challenges/<int:challenge_id>/join", methods=["POST"])
@course_access_required
def challenge_join(challenge_id):
    c = _get(challenge_id)
    if not ConfirmForm().validate_on_submit():
        abort(400)
    if c.state() == "ended":
        flash(t("ch.flash_ended"), "info")
    else:
        _entry(c, create=True)
        db.session.commit()
        flash(t("ch.flash_joined"), "success")
    return redirect(url_for("learning.challenge", challenge_id=c.id))


@bp.route("/challenges/<int:challenge_id>/submit", methods=["POST"])
@course_access_required
@limiter.limit("30 per hour")
def challenge_submit(challenge_id):
    c = _get(challenge_id)
    if not ConfirmForm().validate_on_submit():
        abort(400)
    if c.state() != "running":
        flash(t("ch.flash_ended") if c.state() == "ended" else t("ch.flash_soon"), "info")
        return redirect(url_for("learning.challenge", challenge_id=c.id))
    answer = (request.form.get("answer") or "").strip()[:4000]
    link = _clean_url(request.form.get("link"))
    if link is False:
        flash(t("ch.flash_bad_link"), "error")
        return redirect(url_for("learning.challenge", challenge_id=c.id))
    if (c.task_en or c.task_ar) and not (answer or link):
        flash(t("ch.flash_empty"), "error")
        return redirect(url_for("learning.challenge", challenge_id=c.id))
    e = _entry(c, create=True)
    first_time = not e.finished
    e.answer, e.link = answer or None, link or None
    if e.status != "reviewed":
        e.status = "done"
    e.done_at = e.done_at or utcnow()
    db.session.flush()
    if first_time:
        from ..journey import award_badges
        award_badges(current_user)
        if c.trainer_id and c.trainer_id != current_user.id:
            notify(c.trainer_id, "notif.challenge_entry", url_for("learning.challenge", challenge_id=c.id),
                   name=current_user.full_name, title=c.title_en, title_ar=c.title_ar)
    db.session.commit()
    if first_time:      # the congratulation screen (points, today's achievements, course progress)
        return redirect(url_for("courses.well_done", challenge=c.id))
    flash(t("flash.saved"), "success")
    return redirect(url_for("learning.challenge", challenge_id=c.id))


@bp.route("/challenges/<int:challenge_id>/room", methods=["POST"])
@course_access_required
def challenge_room(challenge_id):
    """The trainer opens the challenge's live practice room (she can split it into breakout rooms from inside)."""
    c = _get(challenge_id)
    if not is_trainer(current_user) or not ConfirmForm().validate_on_submit():
        abort(403)
    room = c.live_room()
    if not room:
        minutes = request.form.get("minutes", type=int)
        minutes = minutes if minutes in ROOM_CHOICES else 30
        capacity = min(max(request.form.get("capacity", type=int) or 20, 2), 30)
        room = PracticeRoom(title=c.t("title", get_locale())[:160],
                            level=c.level, capacity=capacity, host_id=current_user.id,
                            duration_minutes=minutes, ends_at=utcnow() + timedelta(minutes=minutes))
        db.session.add(room)
        db.session.flush()
        db.session.add(RoomMember(room_id=room.id, user_id=current_user.id, last_seen=utcnow()))
        c.room_id = room.id
        link = url_for("practice.room", room_id=room.id)
        for e in c.entries:
            if e.user_id != current_user.id:
                notify(e.user_id, "notif.challenge_room", link, title=c.title_en, title_ar=c.title_ar)
        db.session.commit()
    return redirect(url_for("practice.room", room_id=room.id))
