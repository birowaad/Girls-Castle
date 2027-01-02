from flask import Blueprint, render_template, redirect, url_for, flash, abort, request
from flask_login import login_required, current_user

from ..decorators import community_access_required, member_access_required
from ..extensions import db, limiter
from ..forms import ProgressForm, ConfirmForm
from ..i18n import get_locale, translate as t
from ..models import Notification, ProgressRecord, Certificate
from ..services import member_stats, check_achievements, notify

bp = Blueprint("member", __name__)


@bp.route("/")
@login_required
def dashboard():
    from ..journey import refresh, practice_time, badge_progress, next_badge, rank_for, shows_rank
    contrib = refresh(current_user)
    db.session.commit()
    from .. import free_month
    free_month.renew(current_user)          # at once when she has just finished her part
    stats = member_stats(current_user)
    journey = {"time": practice_time(current_user), "next_badge": next_badge(badge_progress(current_user, contrib)),
               "rank": rank_for(contrib) if shows_rank(current_user) else None}
    from datetime import datetime
    from ..models import Program
    level = current_user.profile.english_level if current_user.profile else "A1-A2"
    # only her own current courses (app/my_courses.py): no list or suggestion of other courses once she has one
    from ..my_courses import tower1, sees_everything
    m1 = tower1(current_user)
    now_ids = {c["e"].id for c in m1["current"] + m1["waiting"]}
    suggestion = None if now_ids else next(
        (p for p in Program.query.filter_by(is_published=True).filter(Program.tower != 2).order_by(Program.sort_order)
         if level in p.level_list() and p.open_batches()), None)
    hour = datetime.now().hour
    greeting = "member.morning" if hour < 12 else "member.afternoon" if hour < 18 else "member.evening"
    from ..models import PlacementAttempt, EventRSVP, Event
    from ..models.base import utcnow
    courses = _course_cards(current_user, m1["current"])
    placement = (PlacementAttempt.query.filter_by(user_id=current_user.id)
                 .order_by(PlacementAttempt.created_at.desc()).first())
    from datetime import timedelta, date
    from ..models import FeaturedTopic
    now = utcnow()
    from ..events.audience import my_batch_ids   # events for her batch show here without booking
    from ..tower_challenge import dashboard_card, my_event_ids
    soon = (Event.query.filter(Event.rsvps.any(EventRSVP.user_id == current_user.id) | Event.batch_id.in_(my_batch_ids(current_user))
                               | Event.id.in_(my_event_ids(current_user)),
                               Event.is_published.is_(True), Event.starts_at >= now - timedelta(hours=3))
            .order_by(Event.starts_at).limit(8).all())
    soon = [e for e in soon if e.starts_at + timedelta(minutes=e.duration_minutes or 45) > now]
    my_events = [e for e in soon if e.starts_at >= now][:4]
    today = date.today()
    featured = [f for f in FeaturedTopic.query.filter_by(is_active=True).order_by(FeaturedTopic.position, FeaturedTopic.id).all()
                if f.is_current(today)][:6]
    from ..models import PlatformReview
    my_review = PlatformReview.query.filter_by(user_id=current_user.id).first()
    from ..courses.pulse import course_pulse
    from ..placement.level import level_card
    from ..feedback.service import open_batches, open_weeks
    from ..feedback.reviews import public, quotes
    from ..faq import questions
    return render_template("member/dashboard.html", course_voices=[r for r in public("home") if r.recommend], quotes=quotes(), feedback_for=open_batches(current_user), week_for=open_weeks(current_user), lv=level_card(current_user), pulse=course_pulse(current_user), s=stats, waiting=m1["waiting"],
                           is_team=sees_everything(current_user), progress_form=ProgressForm(), confirm=ConfirmForm(),
                           suggestion=suggestion, greeting=greeting, courses=courses, placement=placement, my_events=my_events,
                           next_event=soon[0] if soon else None, featured=featured,
                           can_review=_can_review(current_user), my_review=my_review, founding=_founding_card(current_user),
                           invite=_invite_card(current_user),
                           d=journey, u=current_user, honor=_honor_preview(), done=_done_card(current_user),
                           tower_ch=dashboard_card(current_user), free_month=free_month.progress(current_user),
                           free_words=free_month.rule_words(free_month.settings()), faq=questions())


@bp.route("/plan")
@login_required
def plan():
    """Her four-week self-study plan, from her first day (app/placement/plan.py)."""
    from .. import free_month
    from ..models import PlacementAttempt
    from ..placement.plan import help_links, plan_for
    from ..placement.routes import no_level
    last = (PlacementAttempt.query.filter_by(user_id=current_user.id)
            .order_by(PlacementAttempt.created_at.desc()).first())
    mine = plan_for(current_user, last)
    month = free_month.progress(current_user)
    return render_template("member/plan.html", plan=mine, waiting=last is not None and not last.level_known and not no_level(last),
                           this_week=month["week"] if month else 1, in_month=month is not None, links=help_links(mine["level"]),
                           words=free_month.rule_words(free_month.settings()))


def _course_cards(user, seats):
    """The cards at the top of her home page, one per current course (seats: my_courses.tower1()["current"]):
    the whole course's percentage and week, and today's tasks. "today" is None for a course without lessons yet."""
    from ..courses.progress import overall
    from ..courses.tasks import todays_tasks
    out = []
    for c in seats:
        p = c["program"]
        card = {"program": p, "batch": c["batch"], "today": None}
        if p.modules:
            status = c["progress"]["status"]
            lessons = [ls for m in p.modules for ls in m.lessons if ls.is_released()]
            card.update(status=status, today=todays_tasks(lessons, status),
                        whole=overall(user.id, p, status, batch=c["batch"]))
        out.append(card)
    return out


def _done_card(user):
    """Dashboard: her weekly achievement. The team sees it only if they finished something themselves."""
    from ..done_log import entries
    from ..my_courses import sees_everything
    from ..weekly import charts
    return None if sees_everything(user) and not entries([user.id]) else charts(user)


@bp.route("/done")
@login_required
def done():
    """Everything she has finished in all her courses, newest first, with her marks and her trainer's notes."""
    from ..courses.classmates import can_share
    from ..cheers import attach
    from ..done_log import entries
    per = 50
    rows = entries([current_user.id])
    counts = {}
    for r in rows:
        name = r["program"].t("name", get_locale()) if r["program"] else t("today.castle")
        counts[name] = counts.get(name, 0) + 1
    pages = max(1, -(-len(rows) // per))
    page = min(max(request.args.get("page", 1, type=int), 1), pages)
    return render_template("member/done.html", rows=attach(rows[(page - 1) * per:page * per]), page=page, pages=pages,
                           by_course=sorted(counts.items(), key=lambda x: -x[1]),
                           can_share=can_share(current_user))


@bp.route("/progress-visibility", methods=["POST"])
@member_access_required
def progress_visibility():
    """Show my course progress to my classmates, or hide it (app/courses/classmates.py)."""
    from ..courses.classmates import can_share
    if not ConfirmForm().validate_on_submit() or request.form.get("show") not in ("0", "1") or not can_share(current_user):
        abort(400)
    current_user.profile.show_progress = request.form["show"] == "1"
    db.session.commit()
    flash(t("mates.shown" if current_user.profile.show_progress else "mates.hidden"), "success")
    slug = request.form.get("course")
    return redirect(url_for("courses.course", slug=slug, _anchor="classmates") if slug else url_for("member.done"))


def _honor_preview():
    """The dashboard card: the latest three moments on the wall of honour."""
    from ..honor import wall
    return wall(limit=3, days=30) if current_user.has_full_access else []


def _founding_card(user):
    """Dashboard card for the launch offer: shown while it is open (and to founding members)."""
    from flask import current_app
    from ..founding import is_open, eligible, visit_count, offer_days
    if user.is_founding:
        return {"state": "member"}
    if not is_open() or not eligible(user):
        return None
    return {"state": "open", "visits": visit_count(user) if user.ref_code else 0,
            "need": current_app.config["FOUNDING_VISITS"], "days": offer_days(user)}


def _invite_card(user):
    """Dashboard: her personal link, to invite as many friends as she likes, whatever the state of the launch offer."""
    from ..founding import ensure_code, is_open, visit_count
    if user.is_staff or user.has_role("trainer"):
        return None
    return {"link": url_for("main.referral", code=ensure_code(user), _external=True),
            "visits": visit_count(user) if user.is_founding and is_open() else 0}   # before that, the offer card counts


# ---------------------------------------------------------------- rate the platform
REVIEW_MIN_DAYS = 3   # she should have tried the platform for a few days first


def _can_review(user):
    from datetime import timedelta
    from ..models.base import utcnow
    if user.is_staff or user.has_role("trainer"):
        return False          # staff can't rate their own platform
    return bool(user.created_at and user.created_at <= utcnow() - timedelta(days=REVIEW_MIN_DAYS))


@bp.route("/founding")
@login_required
def founding():
    """Her share link, how many people opened it, and what a founding member gets."""
    from datetime import timedelta
    from flask import current_app
    from ..founding import ensure_code, visit_count, is_open, window_end, eligible, offer_days
    from ..models.base import utcnow
    staff = current_user.is_staff or current_user.has_role("trainer")
    code = None if staff else ensure_code(current_user)
    end = window_end()
    cfg = current_app.config
    days = offer_days(current_user)
    if current_user.is_founding and current_user.founding_until:      # what she really received, not today's offer
        days = round((current_user.founding_until - current_user.founding_at).total_seconds() / 86400)
    return render_template("member/founding.html", code=code, staff=staff,
                           link=url_for("main.referral", code=code, _external=True) if code else None,
                           visits=visit_count(current_user) if code else 0, need=cfg["FOUNDING_VISITS"],
                           open=is_open(), last_day=(end - timedelta(days=1)) if end else None,
                           eligible=eligible(current_user), days=days, discount=cfg["FOUNDING_DISCOUNT"],
                           now=utcnow(), welcome=request.args.get("welcome") == "1")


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


def _profile_data(user, private):
    """Everything the profile page shows. `private` = she is looking at her own profile (or staff)."""
    from ..models import Attendance, Session, Event, EventRSVP, PlacementAttempt
    from ..models.base import utcnow
    from ..services import PRESENT
    now = utcnow()
    sessions = (Session.query.join(Attendance, Attendance.session_id == Session.id)
                .filter(Attendance.user_id == user.id, Attendance.status.in_(PRESENT))
                .order_by(Session.starts_at.desc()).all())
    joined = (Event.query.join(EventRSVP, EventRSVP.event_id == Event.id)
              .filter(EventRSVP.user_id == user.id, Event.starts_at <= now).order_by(Event.starts_at.desc()).all())
    hosted = Event.query.filter(Event.created_by_id == user.id, Event.starts_at <= now, Event.tower_card_id.is_(None)).all()
    hosted_past = [e for e in hosted if e not in joined]
    events = joined + hosted_past
    from ..journey import contribution, badge_progress, rank_for, practice_time, next_badge, shows_rank
    stats = contribution(user)
    minutes = stats["minutes"]   # live sessions, events and real voice-room time
    badges = badge_progress(user, stats)
    owned = [b for b in badges if b["earned"]]
    from ..journey import profile_items
    items = profile_items(user)
    checks = list(items.values())
    speaking = None
    if private:
        attempt = (PlacementAttempt.query.filter_by(user_id=user.id)
                   .order_by(PlacementAttempt.created_at.desc()).first())
        confirmed = (PlacementAttempt.query.filter_by(user_id=user.id, status="confirmed")
                     .order_by(PlacementAttempt.reviewed_at.desc()).first())
        speaking = {"latest": attempt, "confirmed": confirmed}
    time = practice_time(user) if private else None
    from ..journey import minutes_by_kind
    by_kind = minutes_by_kind(user) if private else []
    rank = rank_for(stats) if shows_rank(user) else None
    return {"sessions": sessions, "events": events, "minutes": minutes,
            "total": len(sessions) + len(events), "badges": badges, "earned_n": len(owned),
            "time": time, "by_kind": by_kind, "rank": rank, "next_badge": next_badge(badges) if private else None,
            "complete": round(100 * sum(checks) / len(checks)), "speaking": speaking,
            "missing": [k for k, ok in items.items() if not ok],
            "distinguished": any(b["code"] == "complete_profile" and b["earned"] for b in badges)}


@bp.route("/members/<int:user_id>")
@member_access_required
def person(user_id):
    from ..models import User, Friendship, EventRSVP, Event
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
    private = state == "self" or current_user.has_role("super_admin", "admin", "trainer")
    if state == "self":
        check_achievements(current_user)
    else:
        from ..journey import update_rank
        update_rank(user)
    db.session.commit()
    from ..tower2 import profile_achievements
    from ..tower2_courses import achievement_log, tower_totals
    from ..weekly import charts
    from ..cheers import recent_tasks, teaches
    log = achievement_log(user, limit=12) if private and state != "self" else None      # her own list is /my-castle/done
    return render_template("member/person.html", u=user, state=state, mutual=mutual, friends_n=len(hers),
                           together=together, confirm=ConfirmForm(), d=_profile_data(user, private), private=private,
                           ach=profile_achievements(user, private), weekly=charts(user) if private else None,
                           team_tasks=recent_tasks(user) if teaches(user) else None,
                           ach_log=log, ach_totals=tower_totals(log) if log else {})


@bp.route("/members/<int:user_id>/achievements")
@member_access_required
def achievements(user_id):
    from ..models import User
    user = db.get_or_404(User, user_id)
    if not user.is_active or not user.profile:
        abort(404)
    d = _profile_data(user, False)
    pick = request.args.get("b")
    chosen = next((b for b in d["badges"] if b["code"] == pick), None) or next((b for b in d["badges"] if b["earned"]), None) \
        or (d["badges"][0] if d["badges"] else None)
    return render_template("member/achievements.html", u=user, d=d, chosen=chosen, is_self=user.id == current_user.id)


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
        from ..duo import leave, open_duos, other as duo_friend
        for d in open_duos(current_user.id):      # and their streak together
            if duo_friend(d, current_user.id).id == other.id:
                leave(d, current_user)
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
    from ..events.exclusive import can_attend
    if not can_attend(ev, current_user):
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


# ---------------------------------------------------------------- wall of honour & monthly ranking
@bp.route("/honor")
@community_access_required
def honor():
    from ..honor import wall, opted_in
    from flask import session
    from ..honor_groups import ORDERS, claps, goal, groups, most_practice
    if request.args.get("by") in ORDERS:        # her choice stays while she is signed in
        session["honor_by"] = request.args["by"]
    by = session.get("honor_by", ORDERS[0])
    items = wall()
    clapped, clapped_today = claps(current_user)
    return render_template("member/honor.html", items=items,
                           top=most_practice(current_user),
                           listed=opted_in(current_user), is_member=current_user.has_role("member"),
                           cheered={c.id for c in items if any(x.user_id == current_user.id for x in c.cheers)},
                           by=by, groups=groups(current_user, by=by), goal=goal(current_user), claps=clapped, clapped_today=clapped_today,
                           confirm=ConfirmForm())


@bp.route("/honor/clap/<int:user_id>", methods=["POST"])
@community_access_required
@limiter.limit("60 per minute")
def honor_clap(user_id):
    """👏 for a member in one of the groups (once a day for each member)."""
    from sqlalchemy.exc import IntegrityError
    from ..honor_groups import clap
    if not ConfirmForm().validate_on_submit():
        abort(400)
    done = clap(current_user, user_id)
    if done is None:
        abort(404)
    if done:
        notify(user_id, "notif.clap", url_for("member.honor"), name=current_user.first_name)
        try:
            db.session.commit()
        except IntegrityError:          # pressed twice
            db.session.rollback()
    back = request.form.get("group", "")
    return redirect(url_for("member.honor", _anchor=f"g-{back}" if back.isalnum() else None))


@bp.route("/honor/course/<int:batch_id>", methods=["POST"])
@community_access_required
def honor_course(batch_id):
    """Her own choice, for this batch only: every member sees her first name, her points and her hours of this course, or nobody
    outside the course does."""
    from ..models import Enrollment
    if not ConfirmForm().validate_on_submit() or request.form.get("show") not in ("0", "1"):
        abort(400)
    seat = Enrollment.query.filter_by(user_id=current_user.id, batch_id=batch_id).first()
    if seat is None or not seat.paid:
        abort(404)
    seat.show_points = seat.show_hours = request.form["show"] == "1"
    db.session.commit()
    flash(t("hgroup.agreed" if seat.show_points else "hgroup.withdrawn"), "success")
    return redirect(url_for("member.honor", _anchor=f"g-b{batch_id}"))


@bp.route("/honor/<int:cid>/cheer", methods=["POST"])
@community_access_required
@limiter.limit("60 per minute")
def honor_cheer(cid):
    """Congratulate her (👏). A second press takes it back. She gets one notification per member."""
    from ..models import Celebration, CelebrationCheer
    if not ConfirmForm().validate_on_submit():
        abort(400)
    c = db.get_or_404(Celebration, cid)
    if c.is_hidden:
        abort(404)
    mine = CelebrationCheer.query.filter_by(celebration_id=c.id, user_id=current_user.id).first()
    if mine:
        db.session.delete(mine)
    else:
        db.session.add(CelebrationCheer(celebration_id=c.id, user_id=current_user.id))
        if c.user_id != current_user.id:
            notify(c.user_id, "notif.cheer", url_for("member.honor") + f"#c{c.id}",
                   name=current_user.full_name, name_ar=current_user.full_name)
    db.session.commit()
    if request.headers.get("X-Requested-With") == "fetch":
        from flask import jsonify
        return jsonify({"cheered": not mine, "count": len(c.cheers)})
    return redirect(url_for("member.honor") + f"#c{c.id}")


@bp.route("/honor/<int:cid>/hide", methods=["POST"])
@member_access_required
def honor_hide(cid):
    """Staff can take a moment off the wall."""
    from ..models import Celebration
    if not current_user.has_role("super_admin", "admin", "trainer") or not ConfirmForm().validate_on_submit():
        abort(403)
    c = db.get_or_404(Celebration, cid)
    c.is_hidden = True
    db.session.commit()
    flash(t("flash.saved"), "success")
    return redirect(url_for("member.honor"))


@bp.route("/honor/visibility", methods=["POST"])
@community_access_required
def honor_visibility():
    """Show or hide my name on the wall of honour and in the ranking."""
    if not ConfirmForm().validate_on_submit() or not current_user.profile:
        abort(400)
    current_user.profile.show_on_honor = request.form.get("show") == "1"
    db.session.commit()
    flash(t("honor.shown") if current_user.profile.show_on_honor else t("honor.hidden_msg"), "success")
    return redirect(url_for("member.ranking" if request.form.get("next") == "ranking" else "member.honor"))


from . import suggest_routes  # noqa: E402,F401  (the "help us improve" survey)
from . import streak_routes  # noqa: E402,F401  (her streaks and the points ranking)
from . import clinic_routes  # noqa: E402,F401  (Tower 1 grammar / pronunciation clinic)


@bp.route("/challenge/<int:challenge_id>")
@login_required
def tower_challenge(challenge_id):
    """Her page of a tower challenge: the schedule of her level, one topic card a day, her stones."""
    from datetime import datetime
    from .. import tower_challenge as svc
    from ..events.exclusive import on_team
    from ..events.timing import clock
    from ..models import TowerChallenge, TRACKS
    ch = db.get_or_404(TowerChallenge, challenge_id)
    team = on_team(current_user)
    seat = svc.seat_of(ch, current_user)
    if not team and not (seat and ch.is_published):
        flash(t("tch.not_added"), "info")
        return redirect(url_for("member.dashboard"))
    track = request.args.get("track") if team and request.args.get("track") in TRACKS else seat.track if seat else TRACKS[0]
    return render_template("member/tower_challenge.html", ch=ch, track=track, tracks=TRACKS, team=team, ends=svc.ends_on(ch),
                           v=svc.member_view(ch, track, current_user, show_all=team), attend=svc.ATTEND_MINUTES,
                           usual=datetime.strptime(ch.local_time, "%H:%M"),
                           clock=lambda dt: clock(dt, get_locale()))
