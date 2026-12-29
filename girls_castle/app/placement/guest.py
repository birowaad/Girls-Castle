"""The speaking test on its own public page (/level): one link to share, no account needed first.

Abeer, 2026-12-29: the test must be available both ways, on its own and inside the platform, and lead to the course
that fits. It is the same test: bank.py, analyse.py and scoring.py serve both.

- /level?ref=telegram counts where visitors come from (a word in the link, nothing about the visitor).
- Her answers are kept under a secret token, without a name, address or anything else about her. Only the browser that
  took the test sees the feedback; anyone else who gets the result link sees the level and an invitation.
- When she signs up or signs in, claim() moves the test to her account, where a trainer hears it as usual.
- Everything else is deleted after GUEST_KEEP_DAYS, or at once when she asks. Only the count stays.
- Limits: a few tests a day per browser, a wide limit per address (one mobile network shares an address among many
  women) and GUEST_TESTS_PER_DAY for everybody, which protects the free AI allowance the coach also uses.
"""
import json
import re
from datetime import timedelta

from flask import Blueprint, abort, current_app, flash, g, jsonify, redirect, render_template, request, session, url_for
from flask_login import current_user

from ..extensions import db, limiter
from ..forms import ConfirmForm
from ..i18n import translate as t
from ..models import GuestPlacement, GuestPlacementAudio, PlacementAttempt, PlacementAudio, Role, User
from ..models.base import utcnow
from ..services import notify
from . import analyse
from .bank import draw_tasks

bp = Blueprint("level", __name__)

GUEST_KEEP_DAYS = 7
PER_BROWSER = 3                     # tests a day from one browser (sisters share a phone)
LATE_ROOM = 20                      # who began before the day filled up can still send
MAX_AUDIO = 2 * 1024 * 1024         # one answer; a minute is about 0.25 MB on most phones
TOKEN = "guest_test"                # session: the token of her last test


@bp.before_request
def arabic_first():
    """A shared link opens in Arabic unless she (or the link: ?lang=en) chose a language."""
    asked = request.args.get("lang")
    if asked in current_app.config["LANGUAGES"]:
        session["lang"] = asked
    elif not current_user.is_authenticated and not session.get("lang") and not request.cookies.get("lang"):
        session["lang"] = "ar"
    g.pop("lang", None)


@bp.after_request
def private(resp):
    if request.endpoint != "level.test":
        resp.headers["Cache-Control"] = "no-store"
        resp.headers["X-Robots-Tag"] = "noindex"
        resp.headers["Referrer-Policy"] = "same-origin"      # the token is in the address
    return resp


def _today_count():
    return GuestPlacement.query.filter(GuestPlacement.created_at >= utcnow() - timedelta(days=1)).count()


def _mine_today():
    """How many tests this browser sent today."""
    day, n = (session.get("guest_tests") or ["", 0])[:2]
    return n if day == utcnow().date().isoformat() else 0


def _find(token):
    """The test behind a token while it is still kept, else None."""
    row = GuestPlacement.query.filter_by(token=str(token or "")[:32]).first()
    if row is None or row.details is None or row.created_at < utcnow() - timedelta(days=GUEST_KEEP_DAYS):
        return None
    return row


@bp.route("/level")
def test():
    from ..coach.voice import healthy
    from .routes import _for_page
    if current_user.is_authenticated:
        return redirect(url_for("placement.test"))
    source = re.sub(r"[^a-z0-9_-]", "", (request.args.get("ref") or request.args.get("utm_source") or "").lower())[:20]
    if source:
        session["src"] = source       # the same word the sign-up will use (?ref= links)
    last = _find(session.get(TOKEN))
    prev = json.loads(last.details) if last else {}
    tasks = [_for_page(x) for x in draw_tasks(avoid=[x.get("tid") for x in prev.get("tasks", [])])]
    return render_template("placement/guest_test.html", tasks=tasks, server_hears=healthy(), last=last,
                           used_up=_mine_today() >= PER_BROWSER, keep_days=GUEST_KEEP_DAYS,
                           full=_today_count() >= current_app.config["GUEST_TESTS_PER_DAY"])


@bp.route("/level/submit", methods=["POST"])
@limiter.limit("40 per hour")
def submit():
    from .routes import read_answers
    if current_user.is_authenticated:
        abort(400)
    if _mine_today() >= PER_BROWSER:
        return jsonify({"error": "wait", "message": t("lvl.used_up")}), 429
    if _today_count() >= current_app.config["GUEST_TESTS_PER_DAY"] + LATE_ROOM:
        return jsonify({"error": "full", "message": t("lvl.full")}), 429
    items, audio = read_answers()
    audio = [x if x and len(x[1]) <= MAX_AUDIO else None for x in audio]
    if not any(audio) and not any(x["transcript"] for x in items):
        return jsonify({"error": "empty"}), 422
    row = GuestPlacement(source=(session.get("src") or "")[:20] or None,
                         details=json.dumps({"v": 2, "state": "working", "since": utcnow().isoformat(),
                                             "speech_recognised": False, "tasks": items}))
    db.session.add(row)
    db.session.flush()
    for n, item in enumerate(audio):
        if item:
            db.session.add(GuestPlacementAudio(guest_id=row.id, n=n, mime=item[0], data=item[1]))
    db.session.commit()
    row_id, token = row.id, row.token
    session[TOKEN] = token
    session["guest_tests"] = [utcnow().date().isoformat(), _mine_today() + 1]
    analyse.kick(row_id, guest=True)
    return jsonify({"ok": True, "redirect": url_for("level.result", token=token)})


@bp.route("/level/r/<token>")
def result(token):
    from .advice import course_for
    from .scoring import CRITERIA, cefr_for, feedback
    row = _find(token)
    if row is None:
        flash(t("lvl.gone"), "info")
        return redirect(url_for("level.test"))
    analyse.resume(row)
    db.session.refresh(row)
    d = json.loads(row.details or "{}")
    strength, weak = feedback(d["criteria"]) if d.get("criteria") else (None, [])
    cefr = cefr_for(row.total) if row.level_known else None
    return render_template("placement/guest_result.html", row=row, d=d, criteria=CRITERIA, strength=strength, weak=weak,
                           cefr=cefr, working=d.get("state") == "working", mine=session.get(TOKEN) == row.token,
                           course=course_for(cefr, row.suggested_level) if cefr else None, confirm=ConfirmForm(),
                           until=row.created_at + timedelta(days=GUEST_KEEP_DAYS))


@bp.route("/level/r/<token>/status")
def status(token):
    row = _find(token)
    if row is None:
        return jsonify({"done": True})
    analyse.resume(row)
    db.session.refresh(row)
    return jsonify({"done": json.loads(row.details or "{}").get("state") != "working"})


@bp.route("/level/r/<token>/delete", methods=["POST"])
def delete(token):
    """She wants her answers gone now."""
    row = _find(token)
    if not ConfirmForm().validate_on_submit():
        abort(400)
    if row is None or session.get(TOKEN) != row.token:
        abort(404)
    _empty(row.id)
    db.session.commit()
    session.pop(TOKEN, None)
    flash(t("lvl.deleted"), "success")
    return redirect(url_for("level.test"))


# ---------------------------------------------------------------- to her account, or away
def _empty(row_id, **values):
    """Forget what was said in a test, once. True when this call did it."""
    done = (GuestPlacement.query.filter(GuestPlacement.id == row_id, GuestPlacement.details.isnot(None))
            .update({"details": None, **values}, synchronize_session=False))
    GuestPlacementAudio.query.filter_by(guest_id=row_id).delete(synchronize_session=False)
    return bool(done)


def remember(token):
    """The sign-up page was opened from a result link (?test=), perhaps in another browser: keep the test for claim()."""
    row = _find(token) if token else None
    if row is not None:
        session[TOKEN] = row.token


def waiting():
    """The test this visitor can still save to an account, or None."""
    return _find(session.get(TOKEN)) if session.get(TOKEN) else None


def claim(user):
    """Right after she signed up or signed in: her test becomes her placement test. Returns the attempt or None. The
    retake rules hold: a member who must still wait keeps the test she has."""
    from .routes import _last_attempt, _next_allowed
    row = waiting()
    session.pop(TOKEN, None)
    if row is None or user.has_role("super_admin", "admin", "trainer"):
        return None
    last = _last_attempt(user.id)
    if last is not None and _next_allowed(last):
        flash(t("lvl.kept_old"), "info")
        return None
    d = json.loads(row.details)
    working = d.get("state") == "working"
    if working:
        d["since"] = utcnow().isoformat()
    sounds = GuestPlacementAudio.query.filter_by(guest_id=row.id).all()
    a = PlacementAttempt(user_id=user.id, quiz_score=0, speaking_score=row.speaking_score, total=row.total,
                         suggested_level=row.suggested_level, details=json.dumps(d), created_at=row.created_at)
    have = {s.n for s in sounds}
    a.audio_files = ",".join(f"db:{n}" if n in have else "" for n in range(len(d.get("tasks", [])))) if have else ""
    db.session.add(a)
    db.session.flush()
    for s in sounds:
        db.session.add(PlacementAudio(attempt_id=a.id, n=s.n, mime=s.mime, data=s.data))
    db.session.flush()
    if not _empty(row.id, claimed_at=utcnow()):     # another request was faster
        db.session.rollback()
        return None
    for staff in User.query.join(Role).filter(Role.name.in_(("super_admin", "admin", "trainer"))):
        notify(staff.id, "notif.placement", url_for("admin.placements"), name=user.full_name, name_ar=user.full_name)
    db.session.commit()
    if working:
        analyse.kick(a.id)
    return a


def purge_old():
    """Delete what was said in guests' tests older than GUEST_KEEP_DAYS. The dates, links and levels stay as counts."""
    old = GuestPlacement.query.filter(GuestPlacement.details.isnot(None),
                                      GuestPlacement.created_at < utcnow() - timedelta(days=GUEST_KEEP_DAYS)).all()
    for row_id in [r.id for r in old]:
        _empty(row_id)
    db.session.commit()
    return len(old)


def numbers(days=30):
    """For the team: {"tests", "saved", "sources": [(link word or "", tests, saved)]} of the last days."""
    rows = (db.session.query(GuestPlacement.source, db.func.count(GuestPlacement.id), db.func.count(GuestPlacement.claimed_at))
            .filter(GuestPlacement.created_at >= utcnow() - timedelta(days=days)).group_by(GuestPlacement.source).all())
    rows = sorted(((s or "", n, c) for s, n, c in rows), key=lambda r: -r[1])
    return {"days": days, "tests": sum(r[1] for r in rows), "saved": sum(r[2] for r in rows), "sources": rows}
