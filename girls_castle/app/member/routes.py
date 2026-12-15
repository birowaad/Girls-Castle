from flask import Blueprint, render_template, redirect, url_for, flash, abort, request
from flask_login import login_required, current_user

from ..decorators import member_access_required
from ..extensions import db, limiter
from ..forms import ProgressForm, ConfirmForm
from ..i18n import translate as t
from ..models import Notification, ProgressRecord, Certificate
from ..services import member_stats, check_achievements, notify

bp = Blueprint("member", __name__)


@bp.route("/")
@login_required
def dashboard():
    check_achievements(current_user)
    db.session.commit()
    stats = member_stats(current_user)
    from datetime import datetime
    from ..models import Program
    level = current_user.profile.english_level if current_user.profile else "A1-A2"
    mine = {b["batch"].program_id for b in stats["batches"]}
    suggestion = next((p for p in Program.query.filter_by(is_published=True).order_by(Program.sort_order)
                       if level in p.level_list() and p.id not in mine and p.open_batches()), None)
    hour = datetime.now().hour
    greeting = "member.morning" if hour < 12 else "member.afternoon" if hour < 18 else "member.evening"
    from ..models import PlacementAttempt, EventRSVP, Event
    from ..models.base import utcnow
    from ..courses.routes import course_progress
    courses = []
    for pid in sorted(mine):
        prog = db.session.get(Program, pid)
        if prog and prog.modules:
            courses.append({"program": prog, **course_progress(current_user.id, prog)})
    placement = (PlacementAttempt.query.filter_by(user_id=current_user.id)
                 .order_by(PlacementAttempt.created_at.desc()).first())
    from datetime import timedelta, date
    from ..models import FeaturedTopic
    now = utcnow()
    soon = (Event.query.join(EventRSVP).filter(EventRSVP.user_id == current_user.id, Event.starts_at >= now - timedelta(hours=3))
            .order_by(Event.starts_at).limit(8).all())
    soon = [e for e in soon if e.starts_at + timedelta(minutes=e.duration_minutes or 45) > now]
    my_events = [e for e in soon if e.starts_at >= now][:4]
    today = date.today()
    featured = [f for f in FeaturedTopic.query.filter_by(is_active=True).order_by(FeaturedTopic.position, FeaturedTopic.id).all()
                if f.is_current(today)][:6]
    from ..models import PlatformReview
    my_review = PlatformReview.query.filter_by(user_id=current_user.id).first()
    return render_template("member/dashboard.html", s=stats, progress_form=ProgressForm(), confirm=ConfirmForm(),
                           suggestion=suggestion, greeting=greeting, courses=courses, placement=placement, my_events=my_events,
                           next_event=soon[0] if soon else None, featured=featured,
                           can_review=_can_review(current_user), my_review=my_review)


# ---------------------------------------------------------------- rate the platform
REVIEW_MIN_DAYS = 3   # she should have tried the platform for a few days first


def _can_review(user):
    from datetime import timedelta
    from ..models.base import utcnow
    if user.is_staff or user.has_role("trainer"):
        return False          # staff can't rate their own platform
    return bool(user.created_at and user.created_at <= utcnow() - timedelta(days=REVIEW_MIN_DAYS))


@bp.route("/review", methods=["GET", "POST"])
@login_required
@limiter.limit("10 per hour", methods=["POST"])
def review():
    from ..models import PlatformReview, REVIEW_ASPECTS
    if not _can_review(current_user):
        flash(t("review.too_soon", n=REVIEW_MIN_DAYS), "info")
        return redirect(url_for("member.dashboard"))
    r = PlatformReview.query.filter_by(user_id=current_user.id).first()
    if request.method == "POST":
        if not ConfirmForm().validate_on_submit():
            abort(400)
        f = request.form

        def stars(name, required=False):
            v = f.get(name, type=int)
            if v is None and not required:
                return None
            if v is None or not 1 <= v <= 5:
                abort(400)
            return v
        if f.get("rating") is None:
            flash(t("review.need_rating"), "error")
            return redirect(url_for("member.review"))
        r = r or PlatformReview(user_id=current_user.id)
        r.rating = stars("rating", True)
        for a in REVIEW_ASPECTS:
            setattr(r, a, stars(a))
        rec = f.get("recommend")
        r.recommend = True if rec == "yes" else False if rec == "no" else None
        new_comment = (f.get("comment") or "").strip()[:600] or None
        changed = new_comment != r.comment
        r.comment = new_comment
        r.can_publish = bool(f.get("can_publish"))
        if changed or r.status is None or r.id is None:
            r.status = "pending"            # any new text is checked again before it is shown
        db.session.add(r)
        db.session.flush()
        from ..models import User, Role
        for staff in User.query.join(Role).filter(Role.name.in_(("super_admin", "admin"))):
            notify(staff.id, "notif.review", url_for("admin.reviews"), name=current_user.full_name, name_ar=current_user.full_name)
        db.session.commit()
        flash(t("review.thanks"), "success")
        return redirect(url_for("member.dashboard"))
    return render_template("member/review.html", r=r, aspects=REVIEW_ASPECTS, confirm=ConfirmForm())


@bp.route("/activity", methods=["POST"])
@login_required
def log_activity():
    form = ProgressForm()
    if form.validate_on_submit():
        db.session.add(ProgressRecord(user_id=current_user.id, kind=form.kind.data, note=form.note.data.strip()))
        db.session.flush()
        check_achievements(current_user)
        db.session.commit()
        flash(t("flash.activity_logged"), "success")
    else:
        flash(t("v.required"), "error")
    return redirect(url_for("member.dashboard"))


@bp.route("/notifications/read", methods=["POST"])
@login_required
def read_notifications():
    if not ConfirmForm().validate_on_submit():
        abort(400)
    Notification.query.filter_by(user_id=current_user.id, is_read=False).update({"is_read": True})
    db.session.commit()
    return redirect(url_for("member.dashboard"))


@bp.route("/certificate/<code>")
@login_required
def certificate(code):
    return redirect(url_for("main.verify_certificate", code=code))


# ---------------------------------------------------------------- members & friends
def _member_query():
    """Members and trainers (admin accounts are not listed)."""
    from ..models import User, MemberProfile, Role
    return (User.query.join(MemberProfile).join(Role, User.role_id == Role.id)
            .filter(User.is_active_account.is_(True), User.id != current_user.id, Role.name.in_(("member", "trainer"))))


def _friend_state(other_id):
    """none | sent | received | friends"""
    from ..models import Friendship
    f = Friendship.between(current_user.id, other_id)
    if not f:
        return "none", None
    if f.status == "accepted":
        return "friends", f
    return ("sent" if f.requester_id == current_user.id else "received"), f


@bp.route("/members")
@member_access_required
def directory():
    from ..models import User, MemberProfile, Friendship, LEVELS
    from ..forms import COUNTRIES, GOALS
    q = _member_query()
    name = (request.args.get("q") or "").strip()[:60]
    my_goals = [g for g in ((current_user.profile.learning_goals if current_user.profile else "") or "").split(",") if g in GOALS]
    interest = request.args.get("interest")
    interest = interest if interest in GOALS or (interest == "mine" and my_goals) else None
    level = request.args.get("level") if request.args.get("level") in LEVELS else None
    country = request.args.get("country") if request.args.get("country") in COUNTRIES else None
    if name:
        q = q.filter(User.full_name.ilike(f"%{name}%"))
    if level:
        q = q.filter(MemberProfile.english_level == level)
    if country:
        q = q.filter(MemberProfile.country == country)
    if interest == "mine":      # at least one interest in common with me
        q = q.filter(db.or_(*[MemberProfile.learning_goals.like(f"%{g}%") for g in my_goals]))
    elif interest:
        q = q.filter(MemberProfile.learning_goals.like(f"%{interest}%"))
    show = request.args.get("show")
    friends = set(Friendship.friend_ids(current_user.id))
    if show == "friends":
        q = q.filter(User.id.in_(friends or [0]))
    people = q.order_by(User.created_at.desc()).limit(120).all()
    states = {p.id: _friend_state(p.id)[0] for p in people}
    incoming = (Friendship.query.filter_by(addressee_id=current_user.id, status="pending")
                .order_by(Friendship.created_at.desc()).all())
    return render_template("member/directory.html", people=people, states=states, incoming=incoming,
                           levels=LEVELS, countries=COUNTRIES, goals=GOALS, my_goals=my_goals,
                           f={"q": name, "level": level, "country": country, "show": show, "interest": interest},
                           friends_n=len(friends), confirm=ConfirmForm())


@bp.route("/members/<int:user_id>")
@member_access_required
def person(user_id):
    from ..models import User, Friendship, Post, EventRSVP, Event
    from ..models.base import utcnow
    user = db.get_or_404(User, user_id)
    if not user.is_active or not user.profile:
        abort(404)
    if user.id == current_user.id:
        state, fr = "self", None
    else:
        state, fr = _friend_state(user.id)
    mine, hers = set(Friendship.friend_ids(current_user.id)), set(Friendship.friend_ids(user.id))
    mutual = User.query.filter(User.id.in_((mine & hers) or [0])).limit(12).all()
    together = []
    if state in ("friends", "self"):
        together = (Event.query.join(EventRSVP).filter(EventRSVP.user_id == user.id, Event.starts_at >= utcnow())
                    .order_by(Event.starts_at).limit(4).all())
    return render_template("member/person.html", u=user, state=state, mutual=mutual, friends_n=len(hers),
                           posts_n=Post.query.filter_by(author_id=user.id).count(), together=together, confirm=ConfirmForm())


@bp.route("/members/<int:user_id>/friend", methods=["POST"])
@member_access_required
@limiter.limit("60 per hour")
def friend(user_id):
    from ..models import User, Friendship
    if not ConfirmForm().validate_on_submit():
        abort(400)
    other = db.get_or_404(User, user_id)
    if other.id == current_user.id or not other.is_active:
        abort(400)
    action = request.form.get("action")
    state, fr = _friend_state(other.id)
    me = current_user.full_name
    if action == "request" and state == "none":
        db.session.add(Friendship(requester_id=current_user.id, addressee_id=other.id))
        notify(other.id, "notif.friend_request", url_for("member.directory") + "#requests", name=me, name_ar=me)
        flash(t("friends.sent"), "success")
    elif action == "request" and state == "received":
        action = "accept"
    if action == "accept" and state == "received":
        fr.status = "accepted"
        notify(other.id, "notif.friend_accepted", url_for("member.person", user_id=current_user.id), name=me, name_ar=me)
        flash(t("friends.accepted"), "success")
    elif action in ("decline", "cancel", "remove") and fr:
        db.session.delete(fr)
        flash(t("friends.removed"), "info")
    db.session.commit()
    back = request.form.get("next")
    return redirect(back if back and back.startswith("/") and not back.startswith("//") else url_for("member.person", user_id=other.id))


@bp.route("/events/<int:event_id>.ics")
@login_required
def event_ics(event_id):
    """Add-to-calendar file (works with Google, Apple and Outlook calendars)."""
    from flask import make_response
    from datetime import timedelta
    from ..models import Event
    ev = db.get_or_404(Event, event_id)
    if not ev.is_public and not current_user.has_full_access:
        abort(403)
    fmt = "%Y%m%dT%H%M%SZ"
    end = ev.starts_at + timedelta(minutes=ev.duration_minutes or 45)
    link = url_for("events.detail", event_id=ev.id, _external=True)
    title = ev.title.replace("\n", " ").replace(",", r"\,").replace(";", r"\;")
    body = "\r\n".join([
        "BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Girls Castle//EN", "BEGIN:VEVENT",
        f"UID:event-{ev.id}@girlscastle", f"DTSTAMP:{ev.created_at.strftime(fmt)}", f"DTSTART:{ev.starts_at.strftime(fmt)}",
        f"DTEND:{end.strftime(fmt)}", f"SUMMARY:{title} · Girls' Castle", f"URL:{link}", f"DESCRIPTION:{link}",
        "BEGIN:VALARM", "TRIGGER:-PT15M", "ACTION:DISPLAY", "DESCRIPTION:Girls' Castle", "END:VALARM",
        "END:VEVENT", "END:VCALENDAR", ""])
    resp = make_response(body)
    resp.headers["Content-Type"] = "text/calendar; charset=utf-8"
    resp.headers["Content-Disposition"] = f'attachment; filename="girls-castle-{ev.id}.ics"'
    return resp
