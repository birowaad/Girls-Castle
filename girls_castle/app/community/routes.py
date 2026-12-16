from flask import Blueprint, render_template, request, redirect, url_for, flash, abort
from flask_login import login_required, current_user

from ..decorators import member_access_required
from ..extensions import db, limiter
from ..forms import PostForm, CommentForm, ReportForm, ConfirmForm
from ..i18n import translate as t
from ..models import DiscussionTopic, Post, Comment, Reaction, Report, Session, TOPIC_CATEGORIES, REACTIONS
from ..models.base import utcnow
from ..services import check_achievements

bp = Blueprint("community", __name__)


@bp.route("/")
def index():
    cat = request.args.get("category")
    topics = DiscussionTopic.query.filter_by(is_published=True, kind="topic")
    if cat in TOPIC_CATEGORIES:
        topics = topics.filter_by(category=cat)
    else:
        cat = None
    topics = topics.order_by(DiscussionTopic.created_at.desc()).all()
    announcements = (DiscussionTopic.query.filter_by(is_published=True, kind="announcement")
                     .order_by(DiscussionTopic.created_at.desc()).limit(3).all())
    challenge = (DiscussionTopic.query.filter_by(is_published=True, kind="challenge")
                 .order_by(DiscussionTopic.created_at.desc()).first())
    now = utcnow()
    sessions = Session.query.filter(Session.starts_at > now).order_by(Session.starts_at).limit(6).all()
    counts = dict(db.session.query(DiscussionTopic.category, db.func.count(DiscussionTopic.id))
                  .filter_by(is_published=True, kind="topic").group_by(DiscussionTopic.category).all())
    # mini calendar for the current month, weeks starting on Sunday
    import calendar as _cal
    month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    days_in = _cal.monthrange(now.year, now.month)[1]
    month_end = month_start.replace(day=days_in, hour=23, minute=59)
    busy = {s.starts_at.day for s in Session.query.filter(Session.starts_at >= month_start, Session.starts_at <= month_end)}
    weeks = _cal.Calendar(firstweekday=6).monthdayscalendar(now.year, now.month)
    view = request.args.get("view", "upcoming")
    return render_template("community/index.html", topics=topics, category=cat, categories=TOPIC_CATEGORIES,
                           announcements=announcements, challenge=challenge, sessions=sessions, counts=counts,
                           weeks=weeks, busy=busy, today_day=now.day, month_date=now, view=view)


@bp.route("/topic/<int:topic_id>", methods=["GET", "POST"])
def topic(topic_id):
    topic = db.get_or_404(DiscussionTopic, topic_id)
    if not topic.is_published:
        abort(404)
    form = PostForm()
    if form.validate_on_submit():
        if not current_user.is_authenticated:
            abort(401)
        if not current_user.has_full_access:
            flash(t("membership.locked"), "info")
            return redirect(url_for("main.membership"))
        db.session.add(Post(topic_id=topic.id, author_id=current_user.id, body=form.body.data.strip()))
        db.session.flush()
        check_achievements(current_user)
        db.session.commit()
        flash(t("flash.posted"), "success")
        return redirect(url_for("community.topic", topic_id=topic.id))
    posts = [p for p in topic.posts if not p.is_hidden]
    mine = set()
    if current_user.is_authenticated:
        mine = {(r.post_id, r.kind) for r in Reaction.query.filter_by(user_id=current_user.id)}
    return render_template("community/topic.html", topic=topic, posts=posts, form=form,
                           comment_form=CommentForm(), report_form=ReportForm(), confirm=ConfirmForm(),
                           reactions=REACTIONS, mine=mine)


@bp.route("/post/<int:post_id>/comment", methods=["POST"])
@member_access_required
@limiter.limit("20 per minute")
def comment(post_id):
    post = db.get_or_404(Post, post_id)
    form = CommentForm()
    if form.validate_on_submit():
        db.session.add(Comment(post_id=post.id, author_id=current_user.id, body=form.body.data.strip()))
        db.session.flush()
        check_achievements(current_user)
        db.session.commit()
        flash(t("flash.commented"), "success")
    else:
        flash(t("v.required"), "error")
    return redirect(url_for("community.topic", topic_id=post.topic_id) + f"#post-{post.id}")


@bp.route("/post/<int:post_id>/react/<kind>", methods=["POST"])
@member_access_required
def react(post_id, kind):
    if kind not in REACTIONS or not ConfirmForm().validate_on_submit():
        abort(400)
    post = db.get_or_404(Post, post_id)
    existing = Reaction.query.filter_by(post_id=post.id, user_id=current_user.id, kind=kind).first()
    if existing:
        db.session.delete(existing)
    else:
        db.session.add(Reaction(post_id=post.id, user_id=current_user.id, kind=kind))
    db.session.commit()
    return redirect(url_for("community.topic", topic_id=post.topic_id) + f"#post-{post.id}")


@bp.route("/report", methods=["POST"])
@login_required
@limiter.limit("10 per hour")
def report():
    form = ReportForm()
    post_id = request.form.get("post_id", type=int)
    comment_id = request.form.get("comment_id", type=int)
    target = db.session.get(Post, post_id) if post_id else None
    if comment_id:
        c = db.session.get(Comment, comment_id)
        target = c.post if c else None
    if not target:
        abort(404)
    if form.validate_on_submit():
        db.session.add(Report(reporter_id=current_user.id, post_id=post_id, comment_id=comment_id, reason=form.reason.data.strip()))
        db.session.commit()
        from ..telegram import team
        team.alert("moderation", "🛡️ بلاغ جديد من المجتمع على المنصة. راجعيه من لوحة الإدارة ← المجتمع.")
        flash(t("flash.reported"), "success")
    return redirect(url_for("community.topic", topic_id=target.topic_id))


@bp.route("/post/<int:post_id>/delete", methods=["POST"])
@login_required
def delete_post(post_id):
    post = db.get_or_404(Post, post_id)
    if post.author_id != current_user.id and not current_user.is_staff:
        abort(403)
    if not ConfirmForm().validate_on_submit():
        abort(400)
    topic_id = post.topic_id
    db.session.delete(post)
    db.session.commit()
    flash(t("flash.deleted"), "info")
    return redirect(url_for("community.topic", topic_id=topic_id))
