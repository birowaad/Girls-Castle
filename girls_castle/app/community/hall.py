"""The castle community: one place where all members talk and announce their events (Abeer, 2026-12-28).

Who gets in: every member, the trial week included, the team, and students with a confirmed seat in a paid course.
Visitors without an account see nothing of it.
Who announces an event: students of the paid courses, members with an active membership (a founding member too) and the
team. The post shows the event's card, read live from the event, so a changed time or a cancelled event is always right.
Group: a member may write in the name of a course group she is in. It is her choice, never automatic for a discussion,
because it tells the other members that she is in that course. The groups' own messages stay private (courses/circle.py).
Made for slow connections like the course circle, whose table, reactions and page parts it shares: 15 posts a page,
no polling. New posts show as a number in the menu; only a reply or a mention sends a notification.
"""
from flask import render_template, request, url_for
from flask_login import current_user
from sqlalchemy import and_, or_
from sqlalchemy.orm import joinedload, selectinload

from ..cheers import tell_once
from ..courses.circle import (PER_PAGE, _confirm, _shown, _url, body_error, body_from_form, done, loads, mentioned,
                              parent_from_form, refuse, store, view)
from ..courses.circle_extras import Extras, names
from ..decorators import community_access_required
from ..extensions import db, limiter
from ..founding import in_paid_course
from ..i18n import translate as t
from ..models import Batch, CirclePost, Enrollment, Event, Instructor, PAID_ENROLLMENT
from ..models.base import utcnow
from ..services import check_achievements
from .routes import bp

RUNNING = ("upcoming", "open", "running")


def may_announce(user):
    return user.access()[0] in ("staff", "member") or in_paid_course(user)


def posts_query():
    """The visible posts, without the replies."""
    return CirclePost.query.filter(CirclePost.batch_id.is_(None), CirclePost.parent_id.is_(None),
                                   CirclePost.is_hidden.is_(False))


def unseen(user):
    """New posts by others since she last opened the community (since she joined, if she never did)."""
    return posts_query().filter(CirclePost.author_id != user.id,
                                CirclePost.created_at > (user.hall_seen_at or user.created_at)).count()


def my_groups(user):
    """The paid-course groups she may write in the name of, newest first."""
    q = Batch.query.options(joinedload(Batch.program)).order_by(Batch.start_date.desc())
    if user.is_staff:
        q = q.filter(Batch.status.in_(RUNNING))
    elif user.has_role("trainer"):
        q = q.join(Instructor, Instructor.id == Batch.instructor_id).filter(Instructor.user_id == user.id)
    else:
        q = q.join(Enrollment).filter(Enrollment.user_id == user.id, Enrollment.status.in_(PAID_ENROLLMENT))
    return [b for b in q if not b.program.is_free]


# ---- announcing an event ----
def announcement(ev):
    """The post that already announces this event, or another coming date of the same weekly event."""
    same = Event.id == ev.id
    if ev.series_id:
        same = or_(same, and_(Event.series_id == ev.series_id, Event.starts_at > utcnow()))
    return (CirclePost.query.join(Event, Event.id == CirclePost.event_id)
            .filter(CirclePost.batch_id.is_(None), same).order_by(CirclePost.id.desc()).first())


def _hers(ev, user):
    """An event of hers that can be announced (the team: anyone's)."""
    return (ev is not None and ev.is_published and not ev.tower_card_id and ev.ends_at > utcnow()
            and (ev.created_by_id == user.id or user.is_staff))


def my_events(user):
    """Her coming events that are not announced yet; one date for each weekly event."""
    out, seen = [], set()
    for ev in Event.query.filter(Event.created_by_id == user.id, Event.starts_at > utcnow()).order_by(Event.starts_at).limit(100):
        key = ev.series_id or ev.id
        if key not in seen and _hers(ev, user) and not announcement(ev):
            out.append(ev)
        seen.add(key)
    return out[:20]


def event_link(ev):
    """For the event's own page: {"url", "done"}: see its announcement, or announce it. None = nothing to show her."""
    if not current_user.is_authenticated or not _hers(ev, current_user) or not may_announce(current_user):
        return None
    post = announcement(ev)
    if post:
        return None if post.is_hidden else {"url": _url(post), "done": True}
    return {"url": url_for("community.index", event=ev.id, _anchor="write"), "done": False}


def announce_new(ev):
    """The box in the "schedule" form: announce the event she has just made. The caller commits."""
    if may_announce(current_user) and _hers(ev, current_user):
        db.session.add(CirclePost(author_id=current_user.id, body="", is_event=True, event_id=ev.id, tag_batch_id=ev.batch_id))


# ---- the page ----
@bp.route("/", methods=["GET", "POST"])
@community_access_required
@limiter.limit("10 per minute", methods=["POST"], key_func=lambda: f"hall:{current_user.get_id()}")
def index():
    if request.method == "POST":
        return _write()
    from ..events.routes import helpers
    from ..events.timing import member_offset
    show = request.args.get("show") if request.args.get("show") in ("events", "talk") else None
    group = request.args.get("group", type=int)
    flow = posts_query()
    if show:
        flow = flow.filter(CirclePost.is_event.is_(show == "events"))
    if group:
        flow = flow.filter(CirclePost.tag_batch_id == group)
    first_page = not show and not group
    if first_page:                   # pinned posts stand on top there; in a filtered list they keep their place
        flow = flow.filter(CirclePost.is_pinned.is_(False))
    pages = max(1, -(-flow.count() // PER_PAGE))
    page = min(max(request.args.get("page", 1, type=int), 1), pages)
    load = (joinedload(CirclePost.tag_batch).joinedload(Batch.program),
            joinedload(CirclePost.event).selectinload(Event.rsvps), *loads())
    pinned = (posts_query().filter(CirclePost.is_pinned.is_(True)).options(*load).order_by(CirclePost.id.desc()).all()
              if first_page and page == 1 else [])
    posts = flow.options(*load).order_by(CirclePost.id.desc()).offset((page - 1) * PER_PAGE).limit(PER_PAGE).all()
    everyone = {p.author for top in pinned + posts for p in [top, *top.replies]}
    tagged = (Batch.query.filter(Batch.id.in_(posts_query().filter(CirclePost.tag_batch_id.isnot(None))
                                              .with_entities(CirclePost.tag_batch_id)))
              .order_by(Batch.start_date.desc()).limit(12).all())

    can_announce = may_announce(current_user)
    events = my_events(current_user) if can_announce else []
    picked = db.session.get(Event, request.args.get("event", type=int) or 0) if can_announce else None
    picked = picked if _hers(picked, current_user) and not announcement(picked) else None
    if picked and picked not in events:
        events.insert(0, picked)
    html = render_template(
        "community/index.html", batch=None, pinned=pinned, posts=posts, page=page, pages=pages, show=show, group=group,
        tagged=tagged, team={u.id for u in everyone if u.is_staff or u.has_role("trainer")},
        trainers={u.id for u in everyone if u.has_role("trainer")}, i_lead=current_user.is_staff,
        groups=my_groups(current_user), can_announce=can_announce, events=events, picked=picked,
        shown=lambda post, _: _shown(post, ()), **view(None, first_page and page == 1), now=utcnow(), **helpers(member_offset()))
    current_user.hall_seen_at = utcnow()
    db.session.commit()
    return html


def _tell(post):
    """A reply reaches the writer of the post, a mention the one mentioned."""
    here, name = url_for("community.index"), post.author.full_name.replace("|", " ")[:120]
    told = {post.author_id}
    if post.parent_id:
        writer = db.session.get(CirclePost, post.parent_id).author
        if writer.id not in told:
            told.add(writer.id)
            tell_once(writer.id, "notif.hall_reply", here, name=name)
    for user in mentioned(post, names(None)):
        if user.id not in told and (user.has_full_access or in_paid_course(user)):
            tell_once(user.id, "notif.hall_mention", here, name=name)
    check_achievements(post.author)


def _write():
    _confirm()
    here = url_for("community.index")
    parent = parent_from_form(None)
    body, more = body_from_form(), Extras(poll=parent is None)
    if parent:
        error = body_error(body, may_be_empty=bool(more), more=more)
        return refuse(error, here) if error else done(store(_tell, more, parent_id=parent.id, body=body))
    ev = None
    if request.form.get("event_id"):
        ev = db.session.get(Event, request.form.get("event_id", type=int) or 0)
        if not may_announce(current_user):
            return refuse(t("hall.announce_who"), here)
        if not _hers(ev, current_user):
            return refuse(t("hall.cannot"), here)
        old = announcement(ev)
        if old and not (old.nonce and old.nonce == request.form.get("nonce")):   # the same nonce = this form sent again
            return refuse(t("hall.already"), here)
    error = body_error(body, may_be_empty=ev is not None or bool(more), more=more)
    if error:
        return refuse(error, here)
    tag = request.form.get("group", type=int)
    if tag not in {b.id for b in my_groups(current_user)}:
        tag = None
    return done(store(_tell, more, body=body, is_event=ev is not None, event_id=ev.id if ev else None,
                      tag_batch_id=tag or (ev.batch_id if ev else None)))
