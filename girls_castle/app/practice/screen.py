"""Light screen sharing for practice rooms, made for slow networks (members in Sudan).

No video stream. The member who shares picks a screen or window in her browser; every SAMPLE seconds her page
draws it small (at most 960 px wide), compares it with the last picture and, only if it changed, sends one JPEG
(typically 20-80 KB for slides or a document). The others ask every few seconds for the version number (a few
bytes) and download the picture only when it is new. Voice stays in the room's normal call.

Limits, on purpose: it is a slide show, not a video (a moving video on the shared screen shows as a picture every
few seconds); sharing needs a computer browser (iPhone / iPad browsers cannot share a screen), viewing works on any
phone. One member shares at a time; another can take over once the sharer stops or goes quiet for STALE seconds.

Every open room offers it. A moving video is better played with "Watch a lesson together" (app/practice/player.py),
whose state travels in the same small poll (/screen/state).
"""
from datetime import timedelta

from flask import request, jsonify, abort, make_response
from flask_login import login_required, current_user

from ..extensions import db, limiter
from ..models import PracticeRoom, RoomScreen, RoomMember
from ..models.base import utcnow
from .routes import bp, _room_allowed, _can_manage

MAX_BYTES = 300 * 1024   # one picture; a 960 px JPEG of slides is far smaller
STALE = 25               # seconds without a picture or keep-alive -> the share has ended
SAMPLE = 3               # the sharer's page checks her screen every SAMPLE seconds (static/js/screen-lite.js)


def _room(room_id):
    room = db.get_or_404(PracticeRoom, room_id)
    if not _room_allowed(room):
        abort(403)
    return room


def _active(sc, now=None):
    return sc is not None and sc.frame is not None and sc.updated_at >= (now or utcnow()) - timedelta(seconds=STALE)


def _in_room(room):
    return _can_manage(room) or RoomMember.query.filter_by(room_id=room.id, user_id=current_user.id).first() is not None


@bp.route("/room/<int:room_id>/screen/state")
@login_required
def screen_state(room_id):
    room = _room(room_id)
    sc = db.session.get(RoomScreen, room.id)
    on = _active(sc)
    from .player import player_state
    resp = jsonify({"on": on, "v": sc.version if on else 0, "mine": bool(on and sc.sharer_id == current_user.id),
                    "who": sc.sharer.first_name if on else None, "sample": SAMPLE,
                    "player": player_state(room) if room.is_open and _in_room(room) else {"on": False}})
    resp.headers["Cache-Control"] = "no-store"
    return resp


@bp.route("/room/<int:room_id>/screen.jpg")
@login_required
def screen_frame(room_id):
    room = _room(room_id)
    sc = db.session.get(RoomScreen, room.id)
    if not _active(sc):
        abort(404)
    resp = make_response(sc.frame)
    resp.headers["Content-Type"] = "image/jpeg"
    # the URL carries the version (?v=), so a picture never changes under the same URL
    resp.headers["Cache-Control"] = "private, max-age=600"
    resp.headers["X-Content-Type-Options"] = "nosniff"
    return resp


@bp.route("/room/<int:room_id>/screen", methods=["POST"])
@login_required
@limiter.limit("60 per minute")
def screen_push(room_id):
    """The sharer's page sends a new picture (body = JPEG), or an empty body to say "still sharing"."""
    room = _room(room_id)
    if not room.is_open or not _in_room(room):
        abort(403)
    now = utcnow()
    sc = db.session.get(RoomScreen, room.id)
    if _active(sc, now) and sc.sharer_id != current_user.id and not _can_manage(room):
        return jsonify({"error": "busy", "who": sc.sharer.first_name}), 409
    body = request.get_data(cache=False)
    if len(body) > MAX_BYTES:
        abort(413)
    if body and not body.startswith(b"\xff\xd8"):
        abort(415)          # only JPEG pictures
    if not body and not (sc and sc.sharer_id == current_user.id and sc.frame):
        abort(400)          # a keep-alive needs a picture already shared
    if sc is None:
        sc = RoomScreen(room_id=room.id, sharer_id=current_user.id, version=0)
        db.session.add(sc)
    if body:
        sc.frame = body
        sc.version = (sc.version or 0) + 1
    sc.sharer_id = current_user.id
    sc.updated_at = now
    db.session.commit()
    return jsonify({"ok": True, "v": sc.version})


@bp.route("/room/<int:room_id>/screen/stop", methods=["POST"])
@login_required
def screen_stop(room_id):
    room = _room(room_id)
    sc = db.session.get(RoomScreen, room.id)
    if sc and (sc.sharer_id == current_user.id or _can_manage(room)):
        sc.frame = None
        sc.updated_at = utcnow()
        db.session.commit()
    return jsonify({"ok": True})
