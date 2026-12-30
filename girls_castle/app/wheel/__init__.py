"""Member side of the question wheel: a tool inside the events' and practice rooms, not a page of its own (Abeer,
2026-12-30). Rules in service.py."""
from flask import Blueprint, abort, flash, jsonify, redirect, request, url_for
from flask_login import current_user, login_required

from ..extensions import db, limiter
from ..i18n import translate as t
from ..models import PracticeRoom
from . import service
from .bank import LEVELS

bp = Blueprint("wheel", __name__)


@bp.route("/")
@login_required
def index():
    """The wheel had a page here for a few hours: old links lead to the rooms it is in."""
    flash(t("wheel.moved"), "info")
    return redirect(url_for("practice.index"))


@bp.route("/room/<int:room_id>/spin", methods=["POST"])
@login_required
@limiter.limit("20 per minute")
def spin(room_id):
    from ..practice.routes import _can_manage, _room_allowed
    room = db.get_or_404(PracticeRoom, room_id)
    if (not room.is_open or not _room_allowed(room) or not service.shown_in(room)
            or (current_user.id not in room.member_ids() and not _can_manage(room))):
        abort(403)
    data = request.get_json(silent=True) or {}
    swap = data.get("swap") is True
    if swap:        # only the member whose turn it is, or whoever runs the room, changes the question
        now = service.state(room)
        if not now or (now["uid"] != current_user.id and not _can_manage(room)):
            abort(403)
    level = data.get("level") if data.get("level") in LEVELS else None
    return jsonify({"wheel": service.spin(room, level, swap)})
