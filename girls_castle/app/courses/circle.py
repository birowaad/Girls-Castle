"""The course circle: a small community inside the platform for one batch, its trainer and her students.

Who gets in: students with a confirmed seat in the batch, the course's trainers and the admins. Nobody else can open
it, see that it has messages, or react. Free courses have no seats, so they have no circle.
What it does: messages about the course, one level of replies, one reaction per person; the trainer (and the admins)
can pin a message and remove any; everyone can remove her own and report one.
Made for slow connections: text only, 15 messages a page, no polling, and a message sent again after a cut connection
is not posted twice (CirclePost.nonce).

The castle community for all members (app/community/hall.py) keeps its messages in the same table with no batch, and
shares the reactions, pin, delete and saving code here: `batch` is None there, and only the admins are its team.
"""
import re
import uuid

from flask import abort, flash, jsonify, redirect, render_template, request, url_for
from flask_login import current_user
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import joinedload, selectinload

from ..cheers import tell_once
from ..decorators import community_access_required, member_access_required
from ..extensions import db, limiter
from ..forms import ConfirmForm
from ..i18n import translate as t
from ..models import (Batch, CHEER_KINDS, CirclePost, CircleReaction, CircleSeen, Enrollment, Report,
                      PAID_ENROLLMENT)
from ..models.base import utcnow
from .routes import bp

PER_PAGE = 15
BODY_MAX = 2000


def is_team(user, batch):
    """The trainers of this course, and the admins."""
    if user.is_staff:
        return True
    if batch is None:
        return False
    return user.has_role("trainer") and any(
        b.instructor and b.instructor.user_id == user.id for b in batch.program.batches)


def can_enter(user, batch):
    if batch.program.is_free:
        return False
    return is_team(user, batch) or Enrollment.query.filter(
        Enrollment.batch_id == batch.id, Enrollment.user_id == user.id,
        Enrollment.status.in_(PAID_ENROLLMENT)).first() is not None


def my_circles(user, program):
    """The circles of this course that she can open, newest batch first: [{"batch", "new"}]."""
    if program.is_free:
        return []
    batches = sorted((b for b in program.batches if can_enter(user, b)), key=lambda b: b.start_date, reverse=True)
    return [{"batch": b, "new": unseen(user, b)} for b in batches]


def unseen(user, batch):
    """Messages and replies by others since she last opened the circle."""
    seen = db.session.get(CircleSeen, (user.id, batch.id))
    q = CirclePost.query.filter(CirclePost.batch_id == batch.id, CirclePost.author_id != user.id,
                                CirclePost.is_hidden.is_(False))
    return q.filter(CirclePost.created_at > seen.seen_at).count() if seen else q.count()


def _mark_seen(batch):
    row = db.session.get(CircleSeen, (current_user.id, batch.id))
    if row:
        row.seen_at = utcnow()
    else:
        db.session.add(CircleSeen(user_id=current_user.id, batch_id=batch.id, seen_at=utcnow()))
    try:
        db.session.commit()
    except IntegrityError:        # two tabs opened it for the first time together
        db.session.rollback()


def _open(batch_id):
    batch = db.get_or_404(Batch, batch_id)
    if not can_enter(current_user, batch):
        abort(403)
    return batch


def _post(post_id):
    """A message she may see; 404 / 403 otherwise."""
    post = db.get_or_404(CirclePost, post_id)
    if post.batch_id is not None:
        _open(post.batch_id)
    if post.is_hidden or (post.parent_id and db.session.get(CirclePost, post.parent_id).is_hidden):
        abort(404)
    return post


def _confirm():
    if not ConfirmForm().validate_on_submit():
        abort(400)


def _wants_json():
    return request.accept_mimetypes.best == "application/json"


def _url(post):
    """The page and place where this message shows."""
    top = db.session.get(CirclePost, post.parent_id) if post.parent_id else post
    page = 1
    if not top.is_pinned:
        newer = CirclePost.query.filter(CirclePost.batch_id == top.batch_id, CirclePost.parent_id.is_(None),
                                        CirclePost.is_hidden.is_(False), CirclePost.is_pinned.is_(False),
                                        CirclePost.id > top.id).count()
        page = newer // PER_PAGE + 1
    return _home(top.batch_id, page=page if page > 1 else None, _anchor=f"m{post.id}")


def _home(batch_id, **args):
    return url_for("courses.circle", batch_id=batch_id, **args) if batch_id else url_for("community.index", **args)


def _tell(post):
    """The trainer's message reaches the whole batch; a student's message reaches the batch's trainer; a reply reaches
    the writer of the message."""
    batch = post.batch
    link = url_for("courses.circle", batch_id=batch.id)
    course = {"program": batch.program.name_en.replace("|", " ")[:90], "program_ar": batch.program.name_ar.replace("|", " ")[:90]}
    told = {post.author_id}
    if post.parent_id:
        writer = db.session.get(CirclePost, post.parent_id).author
        if writer.id not in told and can_enter(writer, batch):
            told.add(writer.id)
            tell_once(writer.id, "notif.circle_reply", link, **course)
    elif is_team(post.author, batch):
        for e in batch.enrollments:
            if e.status in PAID_ENROLLMENT and e.user_id not in told:
                told.add(e.user_id)
                tell_once(e.user_id, "notif.circle_trainer", link, **course)
    trainer = batch.instructor.user_id if batch.instructor else None
    if trainer and trainer not in told:
        tell_once(trainer, "notif.circle_new", link, **course)


@bp.route("/circle/<int:batch_id>", methods=["GET", "POST"])
@member_access_required
@limiter.limit("20 per minute", methods=["POST"], key_func=lambda: f"circle:{current_user.get_id()}")
def circle(batch_id):
    batch = _open(batch_id)
    if request.method == "POST":
        return _write(batch)
    top = CirclePost.query.filter(CirclePost.batch_id == batch.id, CirclePost.parent_id.is_(None),
                                  CirclePost.is_hidden.is_(False))
    flow = top.filter(CirclePost.is_pinned.is_(False))
    pages = max(1, -(-flow.count() // PER_PAGE))
    page = min(max(request.args.get("page", 1, type=int), 1), pages)
    load = (joinedload(CirclePost.author), selectinload(CirclePost.reactions),
            selectinload(CirclePost.replies).joinedload(CirclePost.author),
            selectinload(CirclePost.replies).selectinload(CirclePost.reactions))
    pinned = top.filter(CirclePost.is_pinned.is_(True)).options(*load).order_by(CirclePost.id.desc()).all() if page == 1 else []
    posts = flow.options(*load).order_by(CirclePost.id.desc()).offset((page - 1) * PER_PAGE).limit(PER_PAGE).all()
    everyone = {p.author for top_post in pinned + posts for p in [top_post, *top_post.replies]}
    team = {u.id for u in everyone if is_team(u, batch)}
    seats = Enrollment.query.filter(Enrollment.batch_id == batch.id, Enrollment.status.in_(PAID_ENROLLMENT)).count()
    trainers = {b.instructor.user_id for b in batch.program.batches if b.instructor and b.instructor.user_id}
    html = render_template("courses/circle.html", batch=batch, program=batch.program, pinned=pinned, posts=posts, page=page,
                           pages=pages, team=team, i_lead=is_team(current_user, batch), seats=seats, trainers=trainers,
                           body_max=BODY_MAX, shown=_shown, circle_nonce=lambda: uuid.uuid4().hex)
    _mark_seen(batch)
    return html


def _shown(post, trainers):
    """The reactions of one message: {"mine": kind or None, "counts": {kind: n}, "trainer": [kinds the trainer chose]}."""
    counts, own, lead = {}, None, []
    for r in post.reactions:
        counts[r.kind] = counts.get(r.kind, 0) + 1
        if r.user_id == current_user.id:
            own = r.kind
        if r.user_id in trainers and r.kind not in lead:
            lead.append(r.kind)
    return {"mine": own, "counts": counts, "trainer": lead}


def _write(batch):
    _confirm()
    parent = parent_from_form(batch.id)
    body = body_from_form()
    error = body_error(body)
    if error:
        return refuse(error, _home(batch.id))
    return done(store(_tell, batch_id=batch.id, parent_id=parent.id if parent else None, body=body))


def parent_from_form(batch_id):
    """The message she replies to (in the same place, and not itself a reply), or None."""
    if not request.form.get("parent"):
        return None
    parent = _post(request.form.get("parent", type=int) or 0)
    if parent.batch_id != batch_id or parent.parent_id:
        abort(400)
    return parent


def body_from_form():
    return (request.form.get("body") or "").replace("\r\n", "\n").strip()


def body_error(body, may_be_empty=False):
    if not body and not may_be_empty:
        return t("circle.empty_body")
    return t("circle.too_long", n=BODY_MAX) if len(body) > BODY_MAX else None


def refuse(error, url):
    if _wants_json():
        return jsonify({"ok": False, "error": error}), 400
    flash(error, "error")
    return redirect(url)


def done(post):
    if _wants_json():
        return jsonify({"ok": True, "url": _url(post)})
    return redirect(_url(post))


def store(tell, **fields):
    """Save the message once, however many times the form arrives. tell(post) sends the notifications."""
    nonce = request.form.get("nonce", "")
    nonce = nonce if re.fullmatch(r"[0-9a-f]{32}", nonce) else None
    post = CirclePost.query.filter_by(nonce=nonce, author_id=current_user.id).first() if nonce else None
    if post is None:
        post = CirclePost(author_id=current_user.id, nonce=nonce, **fields)
        db.session.add(post)
        try:
            db.session.flush()
            db.session.refresh(post)
            tell(post)
            db.session.commit()
        except IntegrityError:         # the first try of the same message arrived at the same moment
            db.session.rollback()
            post = CirclePost.query.filter_by(nonce=nonce, author_id=current_user.id).first()
            if post is None:
                raise
    return post


@bp.route("/circle/message/<int:post_id>/react", methods=["POST"])
@community_access_required
@limiter.limit("60 per minute", key_func=lambda: f"circle:{current_user.get_id()}")
def circle_react(post_id):
    _confirm()
    post = _post(post_id)
    kind = request.form.get("kind")
    if kind != "off" and kind not in CHEER_KINDS:
        abort(400)
    for attempt in range(2):
        row = CircleReaction.query.filter_by(post_id=post_id, user_id=current_user.id).first()
        if kind == "off":
            if row:
                db.session.delete(row)
        elif row:
            row.kind = kind
        else:
            db.session.add(CircleReaction(post_id=post_id, user_id=current_user.id, kind=kind))
        try:
            db.session.commit()
            break
        except IntegrityError:
            db.session.rollback()
            if attempt:
                raise
    if _wants_json():
        counts = dict(db.session.query(CircleReaction.kind, db.func.count()).filter_by(post_id=post_id)
                      .group_by(CircleReaction.kind).all())
        return jsonify({"ok": True, "kind": None if kind == "off" else kind, "counts": counts, "message": t("cheer.saved")})
    return redirect(_url(db.session.get(CirclePost, post_id)))


@bp.route("/circle/message/<int:post_id>/<any(pin, unpin, delete):action>", methods=["POST"])
@community_access_required
def circle_manage(post_id, action):
    _confirm()
    post = _post(post_id)
    batch_id, lead = post.batch_id, is_team(current_user, post.batch)
    if action == "delete":
        if not lead and post.author_id != current_user.id:
            abort(403)
        ids = [post.id] + [r.id for r in post.replies]
        Report.query.filter(Report.circle_post_id.in_(ids)).delete(synchronize_session=False)
        db.session.delete(post)
        flash(t("flash.deleted"), "info")
    else:
        if not lead or post.parent_id:
            abort(403)
        post.is_pinned = action == "pin"
    db.session.commit()
    return redirect(_home(batch_id))


@bp.route("/circle/message/<int:post_id>/report", methods=["POST"])
@member_access_required
@limiter.limit("10 per hour")
def circle_report(post_id):
    """Goes to the admins' review list (Admin > Community), like a report anywhere else on the platform."""
    _confirm()
    post = _post(post_id)
    reason = (request.form.get("reason") or "").strip()[:300]
    if reason:
        db.session.add(Report(reporter_id=current_user.id, circle_post_id=post.id, reason=reason))
        db.session.commit()
        from ..telegram import team
        team.alert("moderation", "🛡️ بلاغ جديد من مجلس كورس على المنصة. راجعيه من لوحة الإدارة ← المجتمع.")
        flash(t("flash.reported"), "success")
    else:
        flash(t("v.required"), "error")
    return redirect(_url(post))
