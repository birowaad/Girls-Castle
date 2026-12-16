from flask import Blueprint, render_template, redirect, request, session, url_for, current_app, make_response
from flask_login import current_user

from ..extensions import db, limiter
from ..models import Program, DiscussionTopic, Session
from ..models.base import utcnow

bp = Blueprint("main", __name__)


@bp.route("/")
def home():
    programs = (Program.query.filter_by(is_published=True)
                .order_by(Program.sort_order, Program.id).limit(3).all())
    events = (Session.query.filter(Session.starts_at > utcnow())
              .order_by(Session.starts_at).limit(3).all())
    challenge = (DiscussionTopic.query.filter_by(kind="challenge", is_published=True)
                 .order_by(DiscussionTopic.created_at.desc()).first())
    from ..models import PlatformReview
    approved = PlatformReview.query.filter_by(status="approved").order_by(PlatformReview.updated_at.desc()).all()
    voices = [r for r in approved if r.public][:6]
    rated = PlatformReview.query.filter(PlatformReview.status != "hidden").all()
    rating = {"avg": round(sum(r.rating for r in rated) / len(rated), 1), "n": len(rated)} if len(rated) >= 3 else None
    return render_template("home.html", programs=programs, events=events, challenge=challenge, voices=voices, rating=rating)


@bp.route("/healthz")
@limiter.exempt
def healthz():
    """Uptime check for Render and the keep-awake workflow: cheap, no session cookie, checks the database."""
    from sqlalchemy import text
    try:
        db.session.execute(text("SELECT 1"))
        ok = True
    except Exception as exc:  # report, don't crash: the monitor needs an answer either way
        db.session.rollback()
        current_app.logger.warning("Health check: database unreachable: %s", type(exc).__name__)
        ok = False
    resp = make_response({"status": "ok" if ok else "db_error"}, 200 if ok else 503)
    resp.headers["Cache-Control"] = "no-store"
    return resp


@bp.route("/lang/<code>", methods=["POST", "GET"])
def set_language(code):
    if code not in current_app.config["LANGUAGES"]:
        code = current_app.config["DEFAULT_LANGUAGE"]
    session["lang"] = code
    if current_user.is_authenticated:
        current_user.preferred_language = code
        db.session.commit()
    target = request.referrer or url_for("main.home")
    if not target.startswith(request.host_url):  # never redirect off-site
        target = url_for("main.home")
    resp = make_response(redirect(target))
    resp.set_cookie("lang", code, max_age=60 * 60 * 24 * 365, samesite="Lax", httponly=True)
    return resp


@bp.route("/guidelines")
def guidelines():
    return render_template("guidelines.html")


LEGAL_UPDATED = "2026-12-16"  # change when the privacy policy or terms change


@bp.route("/privacy")
def privacy():
    """Public privacy policy (also the URL given to Google for Sign in with Google)."""
    return render_template("legal/privacy.html", updated=LEGAL_UPDATED)


@bp.route("/terms")
def terms():
    return render_template("legal/terms.html", updated=LEGAL_UPDATED)


TELEGRAM_CHANNEL = "https://t.me/+dRCjMq1wELA4YmNk"
# One membership with every feature; the only difference is how long you pay for.
PLAN_FEATURES = ["plan.f.sessions", "plan.f.coach", "plan.f.resources", "plan.f.events", "plan.f.community",
                 "plan.f.stories", "plan.f.feedback", "plan.f.certificate"]
PLANS = [
    {"code": "monthly", "price": 5, "months": 1},
    {"code": "quarter", "price": 10, "months": 3, "featured": True},
    {"code": "half", "price": 15, "months": 6},
]
for _p in PLANS:
    _p["per_month"] = round(_p["price"] / _p["months"], 2)
    _p["save"] = round(100 - _p["price"] / (PLANS[0]["price"] * _p["months"]) * 100)


def a11y_on():
    """Accessibility mode: her profile setting when signed in, otherwise a cookie on this device."""
    if current_user.is_authenticated and current_user.profile is not None:
        return bool(current_user.profile.a11y_mode)
    return request.cookies.get("gc_a11y") == "1"


@bp.route("/a11y", methods=["POST"])
@limiter.limit("30 per minute")
def toggle_a11y():
    """Turn accessibility mode on or off (button in the header). Kept in her profile and on this device."""
    from ..forms import ConfirmForm
    from flask import abort
    if not ConfirmForm().validate_on_submit():
        abort(400)
    on = request.form.get("on", "1" if not a11y_on() else "0") == "1"
    if current_user.is_authenticated and current_user.profile is not None:
        current_user.profile.a11y_mode = on
        db.session.commit()
    target = request.referrer or url_for("main.home")
    if not target.startswith(request.host_url):
        target = url_for("main.home")
    resp = make_response(redirect(target))
    resp.set_cookie("gc_a11y", "1" if on else "0", max_age=60 * 60 * 24 * 365, samesite="Lax", httponly=True)
    return resp


@bp.app_context_processor
def membership_helpers():
    info = None
    if current_user.is_authenticated:
        kind, left = current_user.access()
        info = {"kind": kind, "left": left}
    from ..avatars import PRESETS
    ctx = {"acc": info, "telegram_channel": TELEGRAM_CHANNEL, "asset_v": current_app.config["ASSET_VERSION"],
           "contact_email": current_app.config.get("CONTACT_EMAIL"),
           "avatar_presets": PRESETS, "shell": None, "year": max(2026, __import__("datetime").date.today().year),
           "tg_enabled": bool(current_app.config.get("TELEGRAM_BOT_TOKEN") and current_app.config.get("TELEGRAM_BOT_USERNAME"))}
    ctx["a11y"] = a11y_on()
    ctx["founding_offer"] = False
    if current_user.is_authenticated and request.endpoint not in (None, "static", "main.service_worker"):
        from ..founding import is_open, eligible
        ctx["founding_offer"] = is_open() and eligible(current_user)
        ctx["shell"] = _shell_data()
    return ctx


def _shell_data():
    """Data for the signed-in layout: notifications, streak, live sessions, friend requests."""
    from datetime import timedelta
    from ..models import Notification, Event, Friendship
    from ..models.base import utcnow
    from ..coach.routes import _streak
    now = utcnow()
    recent = (Event.query.filter(Event.is_published.is_(True), Event.starts_at <= now + timedelta(minutes=10),
                                 Event.starts_at >= now - timedelta(hours=4)).order_by(Event.starts_at).all())
    full = current_user.has_full_access
    live = [e for e in recent if e.starts_at + timedelta(minutes=e.duration_minutes or 45) >= now and (full or e.is_public)]
    nxt = (Event.query.filter(Event.is_published.is_(True), Event.is_public.is_(True), Event.starts_at > now)
           .order_by(Event.starts_at).first())
    return {
        "unread": Notification.query.filter_by(user_id=current_user.id, is_read=False).count(),
        "notes": Notification.query.filter_by(user_id=current_user.id).order_by(Notification.created_at.desc()).limit(6).all(),
        "streak": _streak(current_user.id),
        "live": live[0] if live else None,
        "next_public": nxt,
        "requests": Friendship.query.filter_by(addressee_id=current_user.id, status="pending").count(),
    }


@bp.route("/membership")
def membership():
    from ..founding import is_open, window_end, discounted
    from datetime import timedelta
    user = current_user if current_user.is_authenticated else None
    plans = [dict(p, mine=discounted(p["price"], user)) for p in PLANS]
    end = window_end()
    share_link = None
    if user is not None and is_open():
        from ..founding import eligible, ensure_code
        if eligible(user):
            share_link = url_for("main.referral", code=ensure_code(user), _external=True)
    return render_template("membership.html", plans=plans, features=PLAN_FEATURES, founding_open=is_open(),
                           share_link=share_link,
                           founding_last=(end - timedelta(days=1)) if end else None,
                           founding_cfg=current_app.config)


@bp.route("/r/<code>")
@limiter.limit("40 per minute")
def referral(code):
    """A member's share link: counts the visit towards her founding membership, then shows the home page."""
    from ..founding import record_visit
    from ..models import User
    code = (code or "").lower()[:12]
    owner = User.query.filter_by(ref_code=code).first() if code.isalnum() else None
    if owner:
        record_visit(owner, request.remote_addr, request.headers.get("User-Agent", ""), visitor=current_user)
    return redirect(url_for("main.home"))


@bp.route("/how-it-works")
def how_it_works():
    return render_template("how_it_works.html", plans=PLANS)


@bp.route("/start")
def start():
    return render_template("start.html")


@bp.route("/stories")
def stories():
    from ..models import Story, STORY_LEVELS
    level = request.args.get("level")
    q = Story.query.filter_by(is_published=True)
    if level in STORY_LEVELS:
        q = q.filter_by(level=level)
    else:
        level = None
    return render_template("stories/index.html", stories=q.order_by(Story.level, Story.position, Story.id).all(),
                           levels=STORY_LEVELS, level=level)


@bp.route("/stories/<int:story_id>")
def story(story_id):
    from ..models import Story
    st = db.get_or_404(Story, story_id)
    if not st.is_published:
        from flask import abort
        abort(404)
    same = Story.query.filter(Story.level == st.level, Story.is_published.is_(True), Story.id != st.id).limit(4).all()
    return render_template("stories/story.html", st=st, more=same)


@bp.route("/stories/<int:story_id>/read", methods=["POST"])
def story_read(story_id):
    from flask import abort, flash
    from flask_login import login_required  # noqa: F401
    from ..forms import ConfirmForm
    from ..models import Story, ProgressRecord
    from ..i18n import translate
    if not current_user.is_authenticated:
        return redirect(url_for("auth.login", next=url_for("main.story", story_id=story_id)))
    if not ConfirmForm().validate_on_submit():
        abort(400)
    st = db.get_or_404(Story, story_id)
    note = f"Story read: {st.title}"[:300]
    if not ProgressRecord.query.filter_by(user_id=current_user.id, note=note).first():
        db.session.add(ProgressRecord(user_id=current_user.id, kind="activity", note=note))
        db.session.commit()
    flash(translate("stories.marked"), "success")
    return redirect(url_for("main.story", story_id=st.id))


@bp.route("/sw.js")
def service_worker():
    """Service worker at the site root so it can keep pages for offline reading."""
    resp = make_response(render_template("sw.js", v=current_app.config["ASSET_VERSION"]))
    resp.headers["Content-Type"] = "application/javascript; charset=utf-8"
    resp.headers["Cache-Control"] = "no-cache"
    return resp


@bp.route("/search")
def search():
    """Search members (members only), community topics, stories and upcoming events."""
    from flask_login import login_required  # noqa: F401
    from ..models import User, MemberProfile, DiscussionTopic, Story, Event
    from ..models.base import utcnow
    if not current_user.is_authenticated:
        return redirect(url_for("auth.login", next=request.full_path))
    q = (request.args.get("q") or "").strip()[:60]
    scope = request.args.get("in") if request.args.get("in") in ("members", "topics", "stories", "events") else "members"
    results, locked = [], False
    if q:
        like = f"%{q}%"
        if scope == "members":
            if current_user.has_full_access:
                from ..member.routes import _member_query
                results = _member_query().filter(User.full_name.ilike(like)).limit(40).all()
            else:
                locked = True
        elif scope == "topics":
            results = (DiscussionTopic.query.filter(DiscussionTopic.is_published.is_(True),
                                                    (DiscussionTopic.title_en.ilike(like)) | (DiscussionTopic.title_ar.ilike(like))
                                                    | (DiscussionTopic.prompt_en.ilike(like)) | (DiscussionTopic.prompt_ar.ilike(like)))
                       .limit(40).all())
        elif scope == "stories":
            results = (Story.query.filter(Story.is_published.is_(True), (Story.title.ilike(like)) | (Story.body.ilike(like)))
                       .order_by(Story.position).limit(40).all())
        else:
            q2 = Event.query.filter(Event.is_published.is_(True), Event.starts_at >= utcnow(), Event.title.ilike(like))
            if not current_user.has_full_access:
                q2 = q2.filter(Event.is_public.is_(True))
            results = q2.order_by(Event.starts_at).limit(40).all()
    return render_template("search.html", q=q, scope=scope, results=results, locked=locked)


@bp.route("/certificate/<code>")
def verify_certificate(code):
    """Public certificate page: anyone with the link (employer, university…) can check it is genuine."""
    import segno
    from ..models import Certificate
    cert = Certificate.query.filter_by(code=code.upper()[:32]).first_or_404()
    url = url_for("main.verify_certificate", code=cert.code, _external=True)
    qr = segno.make(url, error="m").svg_inline(scale=3, dark="#3a0005", light=None, border=0)
    mine = current_user.is_authenticated and current_user.id == cert.user_id
    from ..services import certificate_signers
    founder, trainer = certificate_signers(cert)
    return render_template("certificate.html", cert=cert, program=cert.the_program, qr=qr, url=url, mine=mine,
                           founder=founder, trainer=trainer)


@bp.route("/certificate/<code>/signature/<slot>.png")
def certificate_signature(code, slot):
    """A signer's signature, only as part of a genuine, valid certificate (no way to list or fetch them otherwise)."""
    from flask import Response, abort
    from ..models import Certificate, Instructor
    from ..services import certificate_signers
    cert = Certificate.query.filter_by(code=code.upper()[:32]).first_or_404()
    if cert.revoked or slot not in ("founder", "trainer"):
        abort(404)
    founder, trainer = certificate_signers(cert)
    who = founder if slot == "founder" else trainer
    if not who or not who.has_signature:
        abort(404)
    data = db.session.query(Instructor.signature).filter_by(id=who.id).scalar()
    if not data:
        abort(404)
    return Response(data, mimetype="image/png", headers={"Cache-Control": "public, max-age=3600",
                                                          "X-Content-Type-Options": "nosniff"})
