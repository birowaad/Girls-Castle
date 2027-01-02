from pathlib import Path

from flask import Blueprint, render_template, redirect, request, session, url_for, current_app, make_response, abort, flash
from flask_login import current_user, login_required

from . import guest
from ..extensions import db, limiter
from ..i18n import translate as t
from ..models import Program, DiscussionTopic, Session
from ..models.base import utcnow

bp = Blueprint("main", __name__)
guest.register(bp)


def _live_version():
    """The commit this server runs. deploy/deploy.sh writes the REVISION file; without it (local, tests) there is none."""
    try:
        return (Path(__file__).resolve().parents[2] / "REVISION").read_text().strip() or None
    except OSError:
        return None


LIVE_VERSION = _live_version()   # read once, so it is the version of the running code, not of the files on disk


@bp.route("/")
def home():
    """Castle homepage: the four-tower entrance to Girls' Castle."""
    from ..models import PlatformReview
    approved = (PlatformReview.query.filter_by(status="approved")
                .order_by(PlatformReview.updated_at.desc()).all())
    voices = [r for r in approved if r.public][:12]
    rated = PlatformReview.query.filter(PlatformReview.status != "hidden").all()
    rating = {"avg": round(sum(r.rating for r in rated) / len(rated), 1), "n": len(rated)} if len(rated) >= 3 else None
    from .live_now import castle_now
    from ..courses.pulse import course_pulse     # visitors only: members have it on their own page
    from ..free_month import is_open as month_open, settings as month_settings
    free_until = month_settings()["until"] if not current_user.is_authenticated and month_open() else None
    pulse = None if current_user.is_authenticated else course_pulse(None)
    from ..feedback.reviews import public
    return render_template("home.html", course_voices=public("home"), pulse=pulse, voices=voices, rating=rating, free_until=free_until, now_info=castle_now(current_user))


@bp.route("/castle-now")
def castle_now_strip():
    """The homepage 'Now in the castle' strip alone (a few hundred bytes), refreshed every minute while the page is open."""
    from .live_now import castle_now
    resp = make_response(render_template("partials/castle_now.html", now_info=castle_now(current_user)))
    resp.headers["Cache-Control"] = "no-store"
    return resp


@bp.route("/tower/<int:num>/")
def tower(num):
    """A tower of the castle. Every member may enter every tower, and each one shows her profile card with the same
    achievement hours (app/towers.py). Tower 1 = paid speaking courses (the course itself opens after payment),
    Tower 2 = Way to Speak, the free learning center with the weekly / monthly challenges, Tower 3 = the women's
    community (discussions + Book Club), Tower 4 = still being built: her card under the "coming soon" banner."""
    from ..towers import tower_profile
    if num not in (1, 2, 3, 4):
        abort(404)
    signed_in = current_user.is_authenticated
    from ..towers import tower_link_on
    if signed_in and not tower_link_on(num, current_user):
        # a closed tower (Abeer 2026-12-20): members go to their own page, never into Tower 2's learning pages
        flash(t("tw.closed_soon"), "info")
        return redirect(url_for("member.dashboard"))
    if num == 2 and signed_in:
        return redirect(url_for("learning.index"))   # members go straight into the learning center
    if num == 1:
        # Short and clear (Abeer 2026-12-20): no profile card here; the five chambers, then straight to her own course
        from ..my_courses import tower1
        mine = tower1(current_user if signed_in else None)
        return render_template("tower/tower_01.html", seats=mine["current"] + mine["waiting"])
    tp = tower_profile(current_user if signed_in else None, num)
    if num == 3 and signed_in:
        # members enter the women's community: book discussions (Arabic or English)
        rooms = [("books", url_for("bookclub.index"))]
        return render_template("tower/tower_03.html", tp=tp, rooms=rooms)
    # Visitors to towers 2-4 (and members in tower 4): an introduction page showing what waits inside (visitors see it before being asked to sign up)
    learn = url_for("learning.index")
    towers = {
        2: {"icon": "book", "state": "open", "main": learn, "rooms": [
            {"key": "ti.t2.r1", "href": learn, "free": True},
            {"key": "ti.t2.r2", "href": learn + "#challenges", "free": True},
            {"key": "ti.t2.r3", "href": learn + "#challenges", "free": True},
            {"key": "ti.t2.r4", "href": url_for("placement.test"), "free": True}]},
        3: {"icon": "people", "state": "open", "main": url_for("bookclub.index"), "rooms": [
            {"key": "ti.t3.r2", "href": url_for("bookclub.index"), "free": True, "public": True},
            {"key": "ti.t3.r3", "href": None}]},
        4: {"icon": "sprout", "state": "soon", "main": url_for("member.honor"), "rooms": [
            {"key": "ti.t4.r1", "href": None},
            {"key": "ti.t4.r2", "href": None},
            {"key": "ti.t4.r3", "href": None},
            {"key": "ti.t4.r4", "href": url_for("member.honor"), "free": True},
            {"key": "ti.t4.r5", "href": None}]},
    }
    return render_template("tower/intro.html", n=num, tw=towers[num], tp=tp)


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
    body = {"status": "ok" if ok else "db_error"}
    if LIVE_VERSION:
        body["version"] = LIVE_VERSION   # the deploy script and the Deploy workflow check it after each merge
    resp = make_response(body, 200 if ok else 503)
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


LEGAL_UPDATED = "2027-01-02"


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


@bp.route("/theme", methods=["POST"])
@limiter.limit("30 per minute")
@login_required
def save_theme():
    """Keep the day / night choice in her account, for her other devices (js/theme.js)."""
    from flask import abort
    theme = request.form.get("theme")
    if theme not in ("dark", "light") or current_user.profile is None:
        abort(400)
    current_user.profile.theme = theme
    db.session.commit()
    return "", 204


@bp.app_context_processor
def membership_helpers():
    info = None
    if current_user.is_authenticated:
        kind, left = current_user.access()
        info = {"kind": kind, "left": left}
    from ..avatars import PRESETS
    from ..contact import trainer_contact_url, handle as contact_handle
    ctx = {"acc": info, "telegram_channel": TELEGRAM_CHANNEL, "asset_v": current_app.config["ASSET_VERSION"],
           "contact_email": current_app.config.get("CONTACT_EMAIL"),
           "trainer_contact": trainer_contact_url(), "trainer_handle": contact_handle(),
           "avatar_presets": PRESETS, "shell": None, "year": max(2026, __import__("datetime").date.today().year),
           "tg_enabled": bool(current_app.config.get("TELEGRAM_BOT_TOKEN") and current_app.config.get("TELEGRAM_BOT_USERNAME"))}
    ctx["a11y"] = a11y_on()
    ctx["guest_mode"] = guest.guest_mode()
    ctx["founding_offer"] = False
    if current_user.is_authenticated and request.endpoint not in (None, "static", "main.service_worker"):
        from ..founding import is_open, eligible, offer_days
        ctx["founding_offer"] = is_open() and eligible(current_user)
        if ctx["founding_offer"]:
            ctx["founding_offer_days"] = offer_days(current_user)      # side-menu link: "3 months free"
        ctx["shell"] = _shell_data()
    return ctx


def _shell_data():
    """Data for the signed-in layout: notifications, streak, live sessions, friend requests."""
    from datetime import timedelta
    from ..models import Notification, Event, Friendship
    from ..models.base import utcnow
    from ..streak import for_shell
    now = utcnow()
    recent = (Event.query.filter(Event.is_published.is_(True), Event.starts_at <= now + timedelta(minutes=10),
                                 Event.starts_at >= now - timedelta(hours=4)).order_by(Event.starts_at).all())
    from ..events.exclusive import can_attend, locked_for
    live = [e for e in recent if e.starts_at + timedelta(minutes=e.duration_minutes or 45) >= now and can_attend(e, current_user)]
    nxt = (Event.query.filter(Event.is_published.is_(True), Event.is_public.is_(True), Event.starts_at > now)
           .order_by(Event.starts_at).limit(10).all())
    nxt = next((e for e in nxt if not locked_for(e, current_user)), None)
    from ..services import notifications_of
    notes = notifications_of(current_user.id)
    from ..community.hall import unseen
    hall_new = unseen(current_user)
    return {
        "unread": notes.filter(Notification.is_read.is_(False)).count(),
        "notes": notes.order_by(Notification.created_at.desc()).limit(6).all(),
        "streak": for_shell(current_user),
        "live": live[0] if live else None,
        "next_public": nxt,
        "hall_new": hall_new,
        "requests": Friendship.query.filter_by(addressee_id=current_user.id, status="pending").count(),
    }


@bp.route("/membership")
def membership():
    from ..founding import is_open, window_end, discounted, offer_days
    from ..free_month import rule_words, settings as free_settings
    from ..plans import FREE_FEATURES, COURSE_FEATURES, course_cards, paid_plans_open
    from datetime import timedelta
    user = current_user if current_user.is_authenticated else None
    plans_open = paid_plans_open()
    plans = [dict(p, mine=discounted(p["price"], user)) for p in PLANS]
    end = window_end()
    share_link = None
    if user is not None and is_open():
        from ..founding import eligible, ensure_code
        if eligible(user):
            share_link = url_for("main.referral", code=ensure_code(user), _external=True)
    from ..feedback.reviews import quotes
    return render_template("membership.html", quotes=quotes(), plans=plans if plans_open else [], features=PLAN_FEATURES,
                           plans_open=plans_open, founding_open=is_open() and plans_open,
                           free_rule=rule_words(free_settings()), free_features=FREE_FEATURES, course_features=COURSE_FEATURES, courses=course_cards(),
                           course_founding=current_app.config["FOUNDING_DAYS"],
                           share_link=share_link,
                           founding_last=(end - timedelta(days=1)) if end else None,
                           founding_cfg=current_app.config, founding_days=offer_days(user))


@bp.route("/r/<code>")
@limiter.limit("40 per minute")
def referral(code):
    """A member's share link: counts the visit towards her founding membership, then shows the home page."""
    from ..founding import record_visit
    from ..models import User
    code = (code or "").lower()[:12]
    owner = User.query.filter_by(ref_code=code).first() if code.isalnum() else None
    if owner:
        if not current_user.is_authenticated:
            from ..leads import came_from_friend
            came_from_friend()
        record_visit(owner, request.remote_addr, request.headers.get("User-Agent", ""), visitor=current_user)
    return redirect(url_for("main.home"))


@bp.route("/how-it-works")
def how_it_works():
    from ..plans import paid_plans_open
    return render_template("how_it_works.html", plans=PLANS, plans_open=paid_plans_open())


# The members' guide: a public page, so its address goes in the announcements. One title for each page of the PDF.
GUIDE_PDF = "guide/girls-castle-guide.pdf"
GUIDE_PAGES = ("دليلك في القلعة، للعضوة الجديدة", "أول يوم ليك", "اربطي تلغرام الليلة", "شهرك المجاني", "وين تتكلمي؟",
               "اتكلمي مع كل المستويات", "ملفك الشخصي", "كيف بتتحسب دقايقك؟", "نقاطك وألقابك", "الحماسة", "أسبوعك الأول")


@bp.route("/guide")
def guide():
    size = (Path(current_app.static_folder) / GUIDE_PDF).stat().st_size
    return render_template("guide.html", pages=GUIDE_PAGES, pdf_mb=round(size / 1e6, 1))


@bp.route("/guide.pdf")
def guide_pdf():
    """A lasting address for the PDF; the file itself comes from /static/, which the web server sends without the app."""
    return redirect(url_for("static", filename=GUIDE_PDF, v=current_app.config["ASSET_VERSION"]))


@bp.route("/app")
def install_app():
    """How to put the platform on the phone or computer as an app (static/js/app.js shows the button where the
    browser can install it by itself, otherwise the steps for that device)."""
    return render_template("install_app.html")


@bp.route("/start")
def start():
    return render_template("start.html")


@bp.route("/stories")
def stories():
    """The story library became the Book Club; its stories are the club's short reads."""
    level = request.args.get("level")
    return redirect(url_for("bookclub.index", level=level, _anchor="short-reads"), code=301)


@bp.route("/stories/<int:story_id>")
def story(story_id):
    from ..models import Book
    book = Book.query.filter_by(legacy_story_id=story_id).first_or_404()
    return redirect(url_for("bookclub.book", book_id=book.id), code=301)


@bp.route("/sw.js")
def service_worker():
    """Service worker at the site root so it can keep pages for offline reading."""
    resp = make_response(render_template("sw.js", v=current_app.config["ASSET_VERSION"]))
    resp.headers["Content-Type"] = "application/javascript; charset=utf-8"
    resp.headers["Cache-Control"] = "no-cache"
    return resp


@bp.route("/search")
def search():
    """Search members (members only), the Book Club and upcoming events."""
    from flask_login import login_required  # noqa: F401
    from ..models import User, MemberProfile, Book, Event
    from ..models.base import utcnow
    if not current_user.is_authenticated:
        return redirect(url_for("auth.login", next=request.full_path))
    q = (request.args.get("q") or "").strip()[:60]
    scope = request.args.get("in")
    scope = "books" if scope == "stories" else scope   # old links
    scope = scope if scope in ("members", "books", "events") else "members"
    results, locked = [], False
    if q:
        like = f"%{q}%"
        if scope == "members":
            if current_user.has_full_access:
                from ..member.routes import _member_query
                results = _member_query().filter(User.full_name.ilike(like)).limit(40).all()
            else:
                locked = True
        elif scope == "books":
            results = (Book.query.filter(Book.is_published.is_(True),
                                         Book.title.ilike(like) | Book.author.ilike(like) | Book.body.ilike(like)
                                         | Book.summary_en.ilike(like) | Book.summary_ar.ilike(like))
                       .order_by(Book.kind, Book.position).limit(40).all())
        else:
            q2 = Event.query.filter(Event.is_published.is_(True), Event.starts_at >= utcnow(), Event.title.ilike(like),
                                    Event.tower_card_id.is_(None))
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
    from ..courses.completion import issued_early
    early = issued_early(cert)
    if early and current_user.is_authenticated and current_user.id == cert.user_id:
        return redirect(url_for("courses.certificate", slug=cert.the_program.slug))
    if early and not (current_user.is_authenticated and (current_user.is_staff or current_user.has_role("trainer"))):
        abort(404)      # claimed before the course ended: not a valid certificate until she renews it at the end
    url = url_for("main.verify_certificate", code=cert.code, _external=True)
    qr = segno.make(url, error="m").svg_inline(scale=3, dark="#3a0005", light=None, border=0)
    mine = current_user.is_authenticated and current_user.id == cert.user_id
    from ..services import certificate_signers
    founder, trainer = certificate_signers(cert)
    return render_template("certificate.html", cert=cert, program=cert.the_program, qr=qr, url=url, mine=mine,
                           founder=founder, trainer=trainer, void=early or cert.revoked)


@bp.route("/certificate/<code>/signature/<slot>.png")
def certificate_signature(code, slot):
    """A signer's signature, only as part of a genuine, valid certificate (no way to list or fetch them otherwise)."""
    from flask import Response, abort
    from ..models import Certificate, Instructor
    from ..services import certificate_signers
    cert = Certificate.query.filter_by(code=code.upper()[:32]).first_or_404()
    from ..courses.completion import issued_early
    if cert.revoked or slot not in ("founder", "trainer") or issued_early(cert):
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


@bp.route("/course-voice/<int:review_id>/photo")
def course_voice_photo(review_id):
    """Her photo beside her published testimonial: only while it is public and she agreed to show this very photo."""
    from ..models import CourseReview, UserAvatar
    r = db.get_or_404(CourseReview, review_id)
    row = db.session.get(UserAvatar, r.user_id)
    if r.status != "approved" or not r.consented or not {"course", "home"} & set(r.place_list) or not r.public_photo or row is None:
        abort(404)
    resp = make_response(row.data)
    resp.headers["Content-Type"] = row.mime
    resp.headers["Cache-Control"] = "no-cache"      # gone as soon as she takes her consent back
    return resp
