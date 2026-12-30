"""Member side of the question wheel: the page, and turning the wheel in a room (rules in service.py)."""
from flask import Blueprint, abort, jsonify, render_template, request
from flask_login import current_user, login_required

from ..decorators import member_access_required
from ..extensions import db, limiter
from ..models import PracticeRoom
from . import service
from .bank import KINDS, LEVELS

bp = Blueprint("wheel", __name__)


@bp.route("/")
@member_access_required
def index():
    slot = service.current_slot()
    questions = [{"kind": q.kind, "level": q.level, "en": q.text_en, "ar": q.text_ar, "id": q.id}
                 for q in slot.topic.questions] if slot else []
    coming = service.coming_slots(4)
    return render_template("wheel/index.html", slot=slot, questions=questions, coming=coming, kinds=KINDS, levels=LEVELS)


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
