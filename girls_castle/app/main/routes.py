from flask import Blueprint, render_template, redirect, request, session, url_for, current_app, make_response
from flask_login import current_user

from ..extensions import db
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
    return render_template("home.html", programs=programs, events=events, challenge=challenge)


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
