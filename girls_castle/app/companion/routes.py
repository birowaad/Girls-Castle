"""Dalila, the castle companion: help on every page, and the way to the team when she does not know.

brain.py finds the answer, articles.py holds what she knows, support.py passes a question on to the team.
Conversations are not stored: the browser keeps the last few turns for this visit only. Only a question the member
sends to the team herself is saved.
"""
from flask import Blueprint, abort, flash, jsonify, redirect, render_template, request, url_for
from flask_login import current_user, login_required

from ..extensions import limiter
from ..i18n import get_locale, translate as t
from ..models import SupportQuestion
from . import articles, brain, support

bp = Blueprint("companion", __name__)

# ready-made questions under the chat: for visitors, for members, and for paid-course students
READY = {"visitor": ("signup", "level_test", "free_month", "courses"),
         "member": ("first_steps", "join_event", "mic", "telegram"),
         "student": ("my_course", "partner_absent", "mic", "task_not_counted")}


def ready_questions():
    kind = "visitor"
    if current_user.is_authenticated:
        from ..founding import in_paid_course
        kind = "student" if in_paid_course(current_user) else "member"
    ar = get_locale() == "ar"
    return [articles.BY_ID[i].q_ar if ar else articles.BY_ID[i].q_en for i in READY[kind]]


@bp.app_context_processor
def _helpers():
    return {"ready_questions": ready_questions}


def _limit_key():
    return f"u{current_user.id}" if current_user.is_authenticated else (request.remote_addr or "anon")


def _page(**extra):
    mine = (SupportQuestion.query.filter_by(user_id=current_user.id).order_by(SupportQuestion.id.desc()).limit(20).all()
            if current_user.is_authenticated else [])
    return render_template("companion/page.html", mine=mine, **extra)


@bp.route("/companion/")
def page():
    """Full-page version (works without JavaScript and is easy to reach with a screen reader)."""
    return _page()


@bp.route("/companion/ask", methods=["POST"])
@limiter.limit("12 per minute; 120 per day", key_func=_limit_key)
def ask():
    from ..main.routes import a11y_on
    form_post = not request.is_json     # the no-JavaScript form on /companion/
    data = request.form if form_post else (request.get_json(silent=True) or {})
    if not isinstance(data.get("text"), str) or not data["text"].strip():
        abort(400)
    text = data["text"].strip()[:800]
    lang = brain.lang_of(text, get_locale())
    history = data.get("history") if not form_post and isinstance(data.get("history"), list) else []
    got = brain.answer(text, lang, current_user, history, page="/companion/" if form_post else str(data.get("page") or "")[:120],
                       a11y=a11y_on())
    links = brain.links(got["pages"], lang, current_user)
    if form_post:
        return _page(question=text, answer=got["reply"], links=links, solved=got["solved"])
    return jsonify({"reply": got["reply"], "links": links, "ai": got["ai"], "solved": got["solved"]})


@bp.route("/companion/team", methods=["POST"])
@login_required
@limiter.limit("10 per hour", key_func=_limit_key)
def to_team():
    """She sends her question to the team."""
    data = request.form if not request.is_json else (request.get_json(silent=True) or {})
    question, problem = support.send(current_user, str(data.get("text") or ""), str(data.get("page") or ""))
    said = t(f"support.{problem}" if problem else "support.sent", n=support.PER_DAY)
    if request.is_json:
        return jsonify({"ok": question is not None, "message": said}), 200 if question else 400
    flash(said, "success" if question else "error")
    return redirect(url_for("companion.page") + "#my-questions")
