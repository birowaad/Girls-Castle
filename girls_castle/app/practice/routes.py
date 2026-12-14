from flask import Blueprint, render_template, request, redirect, url_for, flash, abort, jsonify, current_app
from flask_login import login_required, current_user

from ..extensions import db, limiter
from ..forms import ConfirmForm
from ..i18n import translate as t
from ..models import PracticeRoom, RoomMember, ChatMessage, LEVELS
from ..services import notify

bp = Blueprint("practice", __name__)


def _can_manage(room):
    root = room.parent or room
    return current_user.is_staff or current_user.has_role("trainer") or root.host_id == current_user.id


def _join(room):
    if not room.is_open:
        return False
    if current_user.id in room.member_ids():
        return True
    if len(room.members) >= room.capacity and not _can_manage(room):
        return False
    db.session.add(RoomMember(room_id=room.id, user_id=current_user.id))
    return True


@bp.route("/")
@login_required
def index():
    rooms = (PracticeRoom.query.filter_by(is_open=True, parent_id=None)
             .order_by(PracticeRoom.created_at.desc()).all())
    return render_template("practice/index.html", rooms=rooms, levels=LEVELS, confirm=ConfirmForm())


@bp.route("/new", methods=["POST"])
@login_required
@limiter.limit("10 per hour")
def new():
    if not ConfirmForm().validate_on_submit():
        abort(400)
    title = (request.form.get("title") or "").strip()[:160]
    level = request.form.get("level") if request.form.get("level") in LEVELS else None
    capacity = min(max(request.form.get("capacity", type=int) or 8, 2), 30)
    if len(title) < 3:
        flash(t("v.required"), "error")
        return redirect(url_for("practice.index"))
    room = PracticeRoom(title=title, level=level, capacity=capacity, host_id=current_user.id)
    db.session.add(room)
    db.session.flush()
    db.session.add(RoomMember(room_id=room.id, user_id=current_user.id))
    db.session.commit()
    return redirect(url_for("practice.room", room_id=room.id))


@bp.route("/room/<int:room_id>")
@login_required
def room(room_id):
    room = db.get_or_404(PracticeRoom, room_id)
    if not room.is_open and not _can_manage(room):
        flash(t("practice.closed"), "info")
        return redirect(url_for("practice.index"))
    joined = _join(room)
    db.session.commit()
    if not joined and current_user.id not in room.member_ids():
        flash(t("practice.full"), "error")
        return redirect(url_for("practice.index"))
    root = room.parent or room
    return render_template("practice/room.html", room=room, root=root, can_manage=_can_manage(room),
                           jitsi=current_app.config["JITSI_DOMAIN"], confirm=ConfirmForm())


@bp.route("/room/<int:room_id>/messages")
@login_required
def messages(room_id):
    room = db.get_or_404(PracticeRoom, room_id)
    if current_user.id not in room.member_ids() and not _can_manage(room):
        abort(403)
    after = request.args.get("after", 0, type=int)
    rows = (ChatMessage.query.filter(ChatMessage.room_id == room.id, ChatMessage.id > after, ChatMessage.is_hidden.is_(False))
            .order_by(ChatMessage.id).limit(100).all())
    return jsonify({
        "messages": [{"id": m.id, "user": m.user.full_name, "mine": m.user_id == current_user.id, "body": m.body,
                      "time": m.created_at.strftime("%H:%M")} for m in rows],
        "members": [rm.user.full_name for rm in room.members],
        "open": room.is_open,
    })


@bp.route("/room/<int:room_id>/messages", methods=["POST"])
@login_required
@limiter.limit("30 per minute")
def post_message(room_id):
    room = db.get_or_404(PracticeRoom, room_id)
    if not room.is_open or (current_user.id not in room.member_ids() and not _can_manage(room)):
        abort(403)
    body = ((request.get_json(silent=True) or {}).get("body") or "").strip()[:1000]
    if not body:
        abort(400)
    msg = ChatMessage(room_id=room.id, user_id=current_user.id, body=body)
    db.session.add(msg)
    db.session.commit()
    return jsonify({"id": msg.id})


@bp.route("/room/<int:room_id>/leave", methods=["POST"])
@login_required
def leave(room_id):
    if not ConfirmForm().validate_on_submit():
        abort(400)
    RoomMember.query.filter_by(room_id=room_id, user_id=current_user.id).delete()
    db.session.commit()
    return redirect(url_for("practice.index"))


@bp.route("/room/<int:room_id>/split", methods=["POST"])
@login_required
def split(room_id):
    """Divide the members of a main room into N breakout rooms (round-robin)."""
    room = db.get_or_404(PracticeRoom, room_id)
    if room.parent_id or not _can_manage(room) or not ConfirmForm().validate_on_submit():
        abort(403)
    count = min(max(request.form.get("count", type=int) or 2, 2), 8)
    for old in room.breakouts:
        old.is_open = False
    members = [m.user_id for m in room.members]
    rooms = []
    for k in range(count):
        b = PracticeRoom(title=f"{room.title} · {k + 1}", level=room.level, capacity=room.capacity,
                         host_id=room.host_id, parent_id=room.id)
        db.session.add(b)
        rooms.append(b)
    db.session.flush()
    for i, uid in enumerate(members):
        target = rooms[i % count]
        db.session.add(RoomMember(room_id=target.id, user_id=uid))
        notify(uid, "notif.breakout", url_for("practice.room", room_id=target.id), room=target.title, room_ar=target.title)
    db.session.commit()
    flash(t("practice.split_done", n=count), "success")
    return redirect(url_for("practice.room", room_id=room.id))


@bp.route("/room/<int:room_id>/close", methods=["POST"])
@login_required
def close(room_id):
    room = db.get_or_404(PracticeRoom, room_id)
    if not _can_manage(room) or not ConfirmForm().validate_on_submit():
        abort(403)
    room.is_open = False
    for b in room.breakouts:
        b.is_open = False
    db.session.commit()
    flash(t("practice.closed"), "info")
    return redirect(url_for("practice.index") if not room.parent_id else url_for("practice.room", room_id=room.parent_id))


@bp.route("/message/<int:msg_id>/hide", methods=["POST"])
@login_required
def hide_message(msg_id):
    m = db.get_or_404(ChatMessage, msg_id)
    if not _can_manage(m.room):
        abort(403)
    m.is_hidden = True
    db.session.commit()
    return jsonify({"ok": True})
