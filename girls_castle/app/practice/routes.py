import re

from flask import Blueprint, render_template, request, redirect, url_for, flash, abort, jsonify, current_app, make_response
from flask import session as cookie
from flask_login import login_required, current_user

from ..decorators import member_access_required
from ..extensions import db, limiter
from ..forms import ConfirmForm
from ..i18n import translate as t
import secrets
from datetime import timedelta

from ..models import (PracticeRoom, RoomMember, ChatMessage, VoicePeer, VoiceSignal, RoomLimit, LEVELS, User, ROOM_MINUTES,
                      ROOM_DEFAULT_MINUTES, ROOM_SEATS, ROOM_EXTEND_MINUTES, ROOM_MAX_MINUTES)
from ..models.base import utcnow
from ..courses.partners import EXTEND_MINUTES
from ..voice.ice import ice_servers
from ..voice import sfu
from ..services import notify
from ..journey import voice_open, voice_beat

bp = Blueprint("practice", __name__)


def _room_allowed(room):
    """Full access, or a guest who RSVP'd to the public event that owns this room, or a student of the batch
    the room's event is for. A paid-course session only for those students (app/events/exclusive.py). Private course rooms (a partner
    call, a batch's live session) only for their pair / batch (app/courses/partners.py)."""
    root = room.parent or room
    if root.kind:
        from ..courses.partners import room_allows
        return room_allows(root, current_user)
    from ..events.audience import invited
    from ..events.exclusive import locked_for, reserved, room_locked_for, room_paid_only
    from ..models import Event, EventRSVP
    ev = Event.query.filter_by(room_id=root.id).first()
    if ev and ev.tower_card_id:       # a tower challenge's session: the seat opens it, not the membership
        return not locked_for(ev, current_user)
    if room_locked_for(root, current_user, ev):
        return False
    if room_paid_only(root, ev) or (ev and reserved(ev)):      # the seat in the course is enough, no membership needed
        return True
    if current_user.has_full_access:
        return True
    if ev and invited(ev, current_user):
        return True
    return bool(ev and ev.is_public and EventRSVP.query.filter_by(event_id=ev.id, user_id=current_user.id).first())


def _team(user):
    return user.is_staff or user.has_role("trainer")


def _can_manage(room):
    """The host, trainers and staff. A batch's live session belongs to its trainer: a student who happened to open
    the room first is not its host. A student who opened a partner call and was then moved to another pair is not
    its host any more."""
    root = room.parent or room
    if _team(current_user):
        return True
    return root.host_id == current_user.id and root.kind != "live" and (root.kind != "pair" or _room_allowed(root))


def _runs_mics(room, user):
    """Who opens and closes the others' microphones, pins a comment or stops a member's comments: the host, trainers
    and staff. In a private partner call the two students are equals, so only the team can."""
    root = room.parent or room
    return _team(user) or (root.host_id == user.id and root.kind is None)


def _limit(room, user_id):
    """The row that holds the host's decisions about this member (made if missing)."""
    row = db.session.get(RoomLimit, (room.id, user_id))
    if row is None:
        row = RoomLimit(room_id=room.id, user_id=user_id)
        db.session.add(row)
    return row


def _quiet(room):
    """Members whose comments and reactions the host stopped (the same in the room and its breakouts)."""
    return [r.user_id for r in RoomLimit.query.filter_by(room_id=room.parent_id or room.id, quiet=True)]


def close_expired():
    """Close every timed room whose time is up (checked on each room request: no background job needed)."""
    n = (PracticeRoom.query.filter(PracticeRoom.is_open.is_(True), PracticeRoom.ends_at.isnot(None),
                                   PracticeRoom.ends_at <= utcnow())
         .update({"is_open": False}, synchronize_session="fetch"))
    if n:
        db.session.commit()
    return n


def _join(room):
    """Take a seat. Only members still present count towards the capacity, so a seat frees itself
    when someone closes the page without pressing Leave."""
    if not room.is_open:
        return False
    now = utcnow()
    mine = next((m for m in room.members if m.user_id == current_user.id), None)
    others = [m for m in room.present(now) if m.user_id != current_user.id]
    if len(others) >= room.capacity and not _can_manage(room):
        return False
    if mine:
        mine.last_seen = now
    else:
        db.session.add(RoomMember(room_id=room.id, user_id=current_user.id, last_seen=now))
    return True


def _seen(room):
    m = RoomMember.query.filter_by(room_id=room.id, user_id=current_user.id).first()
    if m:
        m.last_seen = utcnow()


def _event_rooms(rooms, now):
    """Rooms that belong to a scheduled event: shown only while the event is on (from 15 minutes before)."""
    from ..models import Event
    ids = [r.id for r in rooms]
    out = {}
    if ids:
        for ev in Event.query.filter(Event.room_id.in_(ids), Event.is_published.is_(True)):
            out[ev.room_id] = ev
    return out


@bp.route("/")
@member_access_required
def index():
    from ..events.exclusive import locked_for
    close_expired()
    now = utcnow()
    rooms = (PracticeRoom.query.filter_by(is_open=True, parent_id=None).filter(PracticeRoom.kind.is_(None))
             .order_by(PracticeRoom.created_at.desc()).all())   # private course rooms are reached from the course
    events = _event_rooms(rooms, now)
    shown = []
    for r in rooms:
        ev = events.get(r.id)
        if ev and not (ev.starts_at - timedelta(minutes=15) <= now <= ev.starts_at + timedelta(minutes=ev.duration_minutes + 30)):
            continue   # a scheduled discussion's room appears when the event starts
        if ev and ev.tower_card_id and locked_for(ev, current_user):
            continue   # a tower challenge she is not in
        if not ev and not r.ends_at and not r.present(now) and r.created_at < now - timedelta(days=1):
            continue   # an old room from before timers, left empty
        shown.append(r)
    cutoff = now - timedelta(seconds=PEER_TIMEOUT)
    talking = {(p.room_id, p.user_id) for p in VoicePeer.query.filter(VoicePeer.last_seen >= cutoff,
                                                                     VoicePeer.room_id.in_([r.id for r in shown] or [0]))}
    # live rooms first (someone is in), the ones ending soonest first
    shown.sort(key=lambda r: (not r.present(now), r.ends_at or ((r.created_at or now) + timedelta(days=1))))
    from ..events.exclusive import badge, room_locked_for, room_paid_only
    badges = {r.id: badge(events[r.id]) if r.id in events else t("paidev.badge") if room_paid_only(r) else None for r in shown}
    badges = {k: v for k, v in badges.items() if v}
    locked = {r.id for r in shown if room_locked_for(r, current_user, events.get(r.id))}
    from ..wheel.service import topic_now
    return render_template("practice/index.html", topic_now=topic_now(), rooms=shown, badges=badges, locked=locked, events=events, talking=talking, now=now,
                           levels=LEVELS, minutes=ROOM_MINUTES, default_minutes=ROOM_DEFAULT_MINUTES, seats=ROOM_SEATS,
                           confirm=ConfirmForm())


@bp.route("/new", methods=["POST"])
@member_access_required
@limiter.limit("10 per hour")
def new():
    if not ConfirmForm().validate_on_submit():
        abort(400)
    title = (request.form.get("title") or "").strip()[:160]
    level = request.form.get("level") if request.form.get("level") in LEVELS else None
    capacity = min(max(request.form.get("capacity", type=int) or 4, 2), 30)
    minutes = request.form.get("minutes", type=int)
    minutes = minutes if minutes in ROOM_MINUTES else ROOM_DEFAULT_MINUTES
    if len(title) < 3:
        flash(t("v.required"), "error")
        return redirect(url_for("practice.index"))
    room = PracticeRoom(title=title, level=level, capacity=capacity, host_id=current_user.id,
                        duration_minutes=minutes, ends_at=utcnow() + timedelta(minutes=minutes))
    db.session.add(room)
    db.session.flush()
    db.session.add(RoomMember(room_id=room.id, user_id=current_user.id, last_seen=utcnow()))
    db.session.commit()
    from ..events.exclusive import room_paid_only
    if room_paid_only(room):
        flash(t("paidev.made"), "info")
    return redirect(url_for("practice.room", room_id=room.id))


@bp.route("/room/<int:room_id>")
@login_required
def room(room_id):
    close_expired()
    room = db.get_or_404(PracticeRoom, room_id)
    private = (room.parent or room).kind        # a partner call or a batch's live session
    if private and not _room_allowed(room):
        flash(t("practice.private_" + private), "info")
        return redirect(url_for("member.dashboard"))
    if not _room_allowed(room):
        from ..events.exclusive import note_for, room_event, room_lock_reason, seat_waiting
        why = room_lock_reason(room, current_user)
        if why:
            ev = room_event(room)
            if ev:
                return redirect(url_for("events.detail", event_id=ev.id) + "#paid-only")   # the note there says why
            return render_template("practice/paid_only.html", lock=note_for(why, (room.parent or room).host),
                                   waiting=seat_waiting(current_user))
        flash(t("membership.locked"), "info")
        return redirect(url_for("main.membership"))
    if not room.is_open and not _can_manage(room):
        d = cookie.get("gc_done")
        if d and d.get("room") == room.id and int(utcnow().timestamp()) - int(d.get("at", 0)) < 300:
            return redirect(url_for("practice.well_done"))   # time ran out while she was in the call
        flash(t("practice.closed"), "info")
        return redirect(url_for("practice.index"))
    joined = _join(room)
    db.session.commit()
    from ..models import Event, TowerCard
    tower_card = (TowerCard.query.join(Event, Event.tower_card_id == TowerCard.id)
                  .filter(Event.room_id == (room.parent_id or room.id)).first())
    from ..tower_rooms import next_room, plan, settled
    divided = plan(room.parent or room)
    if divided:                       # many members are divided into equal small rooms (app/tower_rooms.py)
        small = next_room(room, current_user) if not room.parent_id else None
        if small:
            return redirect(url_for("practice.room", room_id=small.id))
        settled(room, current_user)
        db.session.commit()
    if not joined and current_user.id not in room.member_ids():
        flash(t("practice.full"), "error")
        return redirect(url_for("practice.index"))
    root = room.parent or room
    away = away_lesson = None
    if room.kind == "pair" and room.is_open:     # a partner call: tell the partner who is not here yet
        from ..courses import partner_away
        from ..models import PartnerPair
        partner_away.entered(room, current_user)
        away = partner_away.room_note(room, current_user)
        away_lesson = PartnerPair.query.filter_by(room_id=room.id).first().lesson_id if away else None
    left = room.seconds_left() if room.is_open else None
    from ..wheel import service as wheel
    wheel_slot = wheel.slot_now() if room.is_open and wheel.shown_in(room) else None
    from .player import can_start, playable_lessons
    from .files import panel
    return render_template("practice/room.html", room=room, tower_card=tower_card, divided=bool(divided), root=root,
                           wheel_slot=wheel_slot, wheel_open=bool(divided), away=away, away_lesson=away_lesson, can_manage=_can_manage(room), can_mics=_runs_mics(room, current_user), reactions=REACTIONS,
                           seconds_left=left,
                           can_extend=_can_extend(room), extend_minutes=EXTEND_MINUTES,
                           can_play=can_start(room), lessons=playable_lessons(room) if room.is_open and can_start(room) else [],
                           max_cams=_max_cams(), fp=panel(room),
                           voice_provider=current_app.config["VOICE_PROVIDER"],
                           jitsi=current_app.config["JITSI_DOMAIN"], voice_max=current_app.config["VOICE_MAX_PEERS"],
                           confirm=ConfirmForm())


@bp.route("/room/<int:room_id>/messages")
@login_required
def messages(room_id):
    room = db.get_or_404(PracticeRoom, room_id)
    if not _room_allowed(room) or (current_user.id not in room.member_ids() and not _can_manage(room)):
        abort(403)
    after = request.args.get("after", 0, type=int)
    rows = (ChatMessage.query.filter(ChatMessage.room_id == room.id, ChatMessage.id > after, ChatMessage.is_hidden.is_(False))
            .order_by(ChatMessage.id).limit(100).all())
    if room.ends_at and room.is_open and room.ends_at <= utcnow():
        close_expired()
    _seen(room)
    db.session.commit()
    from .files import version
    from ..tower_rooms import next_room
    small = next_room(room, current_user)
    from ..wheel.service import state as wheel_state
    pin = ChatMessage.query.filter_by(room_id=room.id, is_pinned=True, is_hidden=False).first()
    hidden = (db.session.query(ChatMessage.id).filter(ChatMessage.room_id == room.id, ChatMessage.is_hidden.is_(True))
              .order_by(ChatMessage.id.desc()).limit(200).all())
    quiet, runs = _quiet(room), _runs_mics(room, current_user)
    away = extend = None
    if room.kind == "pair" and room.is_open:
        from ..courses.partner_away import room_note
        away = room_note(room, current_user)
        from ..courses.partners import call_clock, extend_note
        call_clock(room)
        extend = extend_note(room, current_user)
    elif not room.kind:
        from ..tower_rooms import extend_note
        extend = extend_note(room, current_user)
    return jsonify({
        "pinned": {"id": pin.id, "user": pin.user.full_name, "body": pin.body} if pin else None,
        "hidden": [i for i, in hidden],                       # taken off the pages that already show them
        "quiet": quiet if runs else [], "me_quiet": current_user.id in quiet,
        "messages": [{"id": m.id, "user": m.user.full_name, "mine": m.user_id == current_user.id, "body": m.body,
                      "uid": m.user_id, "host": _runs_mics(room, m.user),
                      "time": m.created_at.strftime("%H:%M")} for m in rows],
        "members": [rm.user.full_name for rm in room.present()],
        "open": room.is_open, "partner": away,       # partner call: is someone missing (courses/partner_away.py)
        "move": url_for("practice.room", room_id=small.id) if small else None,   # her small room (app/tower_rooms.py)
        "wheel": wheel_state(room),                  # the question everyone sees (app/wheel/service.py)
        "extend": extend,                            # partner call: the "extend the call" box (courses/partners.py)
        "left": room.seconds_left() if room.is_open else 0,
        "files": version(room.parent_id or room.id),
    })


@bp.route("/room/<int:room_id>/messages", methods=["POST"])
@login_required
@limiter.limit("30 per minute")
def post_message(room_id):
    room = db.get_or_404(PracticeRoom, room_id)
    if not _room_allowed(room) or not room.is_open or (current_user.id not in room.member_ids() and not _can_manage(room)):
        abort(403)
    if current_user.id in _quiet(room):
        return jsonify({"error": "quiet"}), 403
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
    member = RoomMember.query.filter_by(room_id=room_id, user_id=current_user.id).first()
    since = member.created_at if member and member.created_at else utcnow() - timedelta(hours=6)
    _last_beat(VoicePeer.query.filter_by(room_id=room_id, user_id=current_user.id).first())
    RoomMember.query.filter_by(room_id=room_id, user_id=current_user.id).delete()
    VoicePeer.query.filter_by(room_id=room_id, user_id=current_user.id).delete()
    res = _practice_added(room_id, since=since)
    return redirect(res.get("summary_url") or url_for("practice.index"))


@bp.route("/room/<int:room_id>/split", methods=["POST"])
@login_required
def split(room_id):
    """Divide the members who are in the main room now into N equal breakout rooms, at random. The team is not counted:
    a trainer goes from room to room."""
    room = db.get_or_404(PracticeRoom, room_id)
    if room.parent_id or not _can_manage(room) or not current_user.has_full_access or not ConfirmForm().validate_on_submit():
        abort(403)
    count = min(max(request.form.get("count", type=int) or 2, 2), 8)
    for old in room.breakouts:
        old.is_open = False
    import random
    members = [m.user_id for m in room.present() if not _team(m.user)]
    random.shuffle(members)
    rooms = []
    for k in range(count):
        b = PracticeRoom(title=f"{room.title} · {k + 1}", level=room.level, capacity=room.capacity,
                         host_id=room.host_id, parent_id=room.id, ends_at=room.ends_at,
                         duration_minutes=room.duration_minutes)
        db.session.add(b)
        rooms.append(b)
    db.session.flush()
    for i, uid in enumerate(members):
        target = rooms[i % count]
        db.session.add(RoomMember(room_id=target.id, user_id=uid, last_seen=utcnow()))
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
    # the host's own call ends too: show her the end-of-session screen if her minutes counted
    peer = VoicePeer.query.filter_by(room_id=room.id, user_id=current_user.id).first()
    if peer:
        _last_beat(peer)
        db.session.delete(peer)
        res = _practice_added(room.id, sid=peer.sid)
        if res.get("summary_url"):
            return redirect(res["summary_url"])
    db.session.commit()
    flash(t("practice.closed"), "info")
    return redirect(url_for("practice.index") if not room.parent_id else url_for("practice.room", room_id=room.parent_id))


def _can_extend(room):
    """The host (or staff) may add a few minutes while the room is open, up to ROOM_MAX_MINUTES in all."""
    root = room.parent or room
    if root.kind == "pair":
        return False        # a partner call has its own button, for everyone in it: extend_call() below
    from ..tower_rooms import is_session
    if is_session(root):
        return False        # a tower challenge's session: once, when its members ask for it (extend_call() too)
    return bool(room.is_open and root.ends_at and _can_manage(room)
                and (root.duration_minutes or 0) + ROOM_EXTEND_MINUTES <= ROOM_MAX_MINUTES)


@bp.route("/room/<int:room_id>/extend", methods=["POST"])
@login_required
def extend(room_id):
    room = db.get_or_404(PracticeRoom, room_id)
    if not ConfirmForm().validate_on_submit() or not _can_extend(room):
        abort(403)
    root = room.parent or room
    root.duration_minutes = (root.duration_minutes or 0) + ROOM_EXTEND_MINUTES
    root.ends_at = root.ends_at + timedelta(minutes=ROOM_EXTEND_MINUTES)
    for b in root.breakouts:
        if b.is_open:
            b.ends_at = root.ends_at
    db.session.commit()
    flash(t("practice.extended", n=ROOM_EXTEND_MINUTES), "success")
    return redirect(url_for("practice.room", room_id=room.id))


@bp.route("/room/<int:room_id>/extend-call", methods=["POST"])
@login_required
@limiter.limit("20 per minute")
def extend_call(room_id):
    """More minutes for a partner call: any of the partners, or the team (app/courses/partners.py). In a tower
    challenge's session: one time, when more than half of the members in the room ask (app/tower_rooms.py)."""
    from ..courses import partners
    from ..models import PartnerPair
    room = db.get_or_404(PracticeRoom, room_id)
    from .. import tower_rooms
    if tower_rooms.is_session(room):
        if not _room_allowed(room):
            abort(403)
        tower_rooms.ask_more(room, current_user)
        db.session.commit()
        return jsonify({"extend": tower_rooms.extend_note(room, current_user),
                        "open": room.is_open, "left": room.seconds_left() if room.is_open else 0})
    pair = PartnerPair.query.filter_by(room_id=room.id).first() if room.kind == "pair" else None
    if pair is None:
        abort(404)
    if not _room_allowed(room):
        abort(403)
    seen = (request.get_json(silent=True) or {}).get("extra")
    if type(seen) is not int:
        abort(400)
    partners.extend_call(pair, current_user.id, seen)
    db.session.commit()
    return jsonify({"extend": partners.extend_note(room, current_user),
                    "open": room.is_open, "left": room.seconds_left() if room.is_open else 0})


@bp.route("/message/<int:msg_id>/hide", methods=["POST"])
@login_required
def hide_message(msg_id):
    m = db.get_or_404(ChatMessage, msg_id)
    if not _can_manage(m.room):
        abort(403)
    m.is_hidden = True
    db.session.commit()
    return jsonify({"ok": True})


@bp.route("/message/<int:msg_id>/pin", methods=["POST"])
@login_required
def pin_message(msg_id):
    """Keep one comment on top of the room's chat, or take it down again."""
    m = db.get_or_404(ChatMessage, msg_id)
    on = (request.get_json(silent=True) or {}).get("on")
    if not _runs_mics(m.room, current_user):
        abort(403)
    if not isinstance(on, bool) or m.is_hidden:
        abort(400)
    ChatMessage.query.filter_by(room_id=m.room_id, is_pinned=True).update({"is_pinned": False})
    m.is_pinned = on
    db.session.commit()
    return jsonify({"ok": True})


@bp.route("/room/<int:room_id>/quiet", methods=["POST"])
@login_required
def quiet(room_id):
    """Stop a member's comments and reactions in this room, or allow them again. She can still listen and talk."""
    room = db.get_or_404(PracticeRoom, room_id)
    data = request.get_json(silent=True) or {}
    target, on = data.get("user"), data.get("on")
    if not _runs_mics(room, current_user):
        abort(403)
    if type(target) is not int or not isinstance(on, bool):
        abort(400)
    user = db.session.get(User, target)
    if not user or not ChatMessage.query.filter_by(room_id=room.id, user_id=target).first():
        abort(404)
    if _runs_mics(room, user):
        abort(403)
    _limit(room.parent or room, target).quiet = on
    db.session.commit()
    return jsonify({"ok": True})


# ---------------------------------------------------------------- built-in voice (WebRTC), cameras optional
# The server only relays the short handshake messages; the audio itself goes directly between phones
# (or through the TURN relay when a mobile network blocks direct connections). The server never records.
# A room's host, trainers and staff can record the voices in their own browser (static/js/room-record.js): the file
# is saved on their device only, everyone in the call sees who is recording, and a member's voice is in it only after
# she agrees to that recording.
PEER_TIMEOUT = 20  # seconds without a poll before someone is considered gone
# Quick reactions: shown for a few seconds with her name. They travel with the poll every page already makes, so they
# cost a slow network almost nothing.
REACTIONS = {"clap": "👏", "heart": "❤️", "flower": "🌸", "thumb": "👍", "smile": "😊", "laugh": "😂"}
REACT_SECONDS = 10   # after this a reaction is old: a page that comes back does not show it
SIGNAL_KINDS = {"offer", "answer", "ice", "bye", "reset"}  # reset = rebuild a broken connection


def _voice_room(room_id):
    room = db.get_or_404(PracticeRoom, room_id)
    if room.is_open and room.ends_at and room.ends_at <= utcnow():
        close_expired()   # time is up: the voice call ends (the browser shows "room closed")
    if (not _room_allowed(room) or not room.is_open
            or (current_user.id not in room.member_ids() and not _can_manage(room))):
        abort(403)
    return room


def _active_peers(room_id):
    cutoff = utcnow() - timedelta(seconds=PEER_TIMEOUT)
    return VoicePeer.query.filter(VoicePeer.room_id == room_id, VoicePeer.last_seen >= cutoff).all()


def _max_cams():
    return current_app.config["VIDEO_MAX_CAMS_SFU" if sfu.enabled() else "VIDEO_MAX_CAMS"]


HOST_AWAY = 120  # seconds: when nobody who runs the microphones has been in the call for this long, they are free again


def _mic_rule(room):
    """allowed(user): may she open her microphone now? The host's decisions hold while someone who runs the
    microphones is in the call (a short drop of hers does not count), so a room is never left silent."""
    choices = {m.user_id: m.mic for m in RoomLimit.query.filter(RoomLimit.room_id == room.id, RoomLimit.mic.isnot(None))}
    if not room.mics_locked and not choices:
        return lambda user: True
    cutoff = utcnow() - timedelta(seconds=HOST_AWAY)
    if not any(_runs_mics(room, p.user) for p in VoicePeer.query.filter(VoicePeer.room_id == room.id, VoicePeer.last_seen >= cutoff)):
        return lambda user: True
    return lambda user: _runs_mics(room, user) or choices.get(user.id, not room.mics_locked)


LATE_POLL = 8        # seconds: a page asks every 2-4 s, so one silent for this long is losing its connection
NET_LATE = 15


def _net(p):
    """Her connection, 0-100 (None = not measured yet)."""
    if p.last_seen < utcnow() - timedelta(seconds=LATE_POLL):
        return min(NET_LATE, p.net if p.net is not None else NET_LATE)
    return p.net


def _peer_json(p, room, allowed):
    """off = the host closed her microphone (the others' browsers then do not play her voice either);
    host = she is one of those who run the microphones."""
    off = not allowed(p.user)
    return {"id": p.user_id, "sid": p.sid, "name": p.user.full_name, "muted": p.muted or off, "pub": bool(p.track_name),
            "off": off, "host": _runs_mics(room, p.user), "net": _net(p),
            "react": [p.react, int(p.react_at.timestamp() * 1000)]
            if p.react and p.react_at and p.react_at > utcnow() - timedelta(seconds=REACT_SECONDS) else None,
            "cam": p.cam, "cam_pub": bool(p.cam_track), "view": p.view,
            "hand": int(p.hand_at.timestamp() * 1000) if p.hand_at else 0}


def _cams_locked(room):
    return (room.parent or room).cams_locked


REC_ID = re.compile(r"[0-9a-f]{16}")


def _rec_param(name):
    v = request.args.get(name) or ""
    return v if REC_ID.fullmatch(v) else None


def _me(room_id, sid):
    """Her voice connection. 409 tells the browser what happened: "replaced" = she joined again from another tab or
    phone (this one stops); "gone" = the server no longer has it (e.g. after a long network drop): it joins again."""
    p = VoicePeer.query.filter_by(room_id=room_id, user_id=current_user.id).first()
    if not p or not sid or p.sid != sid:
        replaced = bool(p and sid and p.sid != sid)
        abort(make_response(jsonify({"error": "replaced" if replaced else "gone"}), 409))
    return p


@bp.route("/room/<int:room_id>/voice/join", methods=["POST"])
@login_required
@limiter.limit("30 per minute")
def voice_join(room_id):
    room = _voice_room(room_id)
    others = [p for p in _active_peers(room.id) if p.user_id != current_user.id]
    use_sfu = sfu.enabled()
    cap = current_app.config["VOICE_MAX_PEERS_SFU" if use_sfu else "VOICE_MAX_PEERS"]
    if len(others) + 1 > cap:
        return jsonify({"error": "full", "max": cap}), 409
    pub = sub = None
    if use_sfu:
        try:
            pub, sub = sfu.new_session(), sfu.new_session()
        except sfu.SfuError as exc:
            current_app.logger.warning("SFU session failed: %s", exc)
            return jsonify({"error": "media"}), 503
    VoiceSignal.query.filter_by(room_id=room.id, to_user_id=current_user.id).delete()
    now = utcnow()
    me = VoicePeer.query.filter_by(room_id=room.id, user_id=current_user.id).first()
    if not me:
        me = VoicePeer(room_id=room.id, user_id=current_user.id, sid="")
        db.session.add(me)
    if not me.last_seen or me.last_seen < now - timedelta(minutes=2):
        me.hand_at = None       # an old visit; a short network drop keeps her place in the queue
    me.sid, me.last_seen = secrets.token_hex(8), now
    db.session.flush()
    allowed = _mic_rule(room)
    me.muted = not allowed(current_user)
    me.net = None
    me.rec_id = me.rec_yes = None       # her page repeats both with every poll
    me.sfu_pub, me.sfu_sub, me.track_name = pub, sub, None
    me.cam, me.view, me.cam_track = False, False, None   # the camera is always off when she joins
    voice_open(current_user.id, room.id, me.sid)
    db.session.commit()
    return jsonify({"me": current_user.id, "sid": me.sid, "mic_allowed": not me.muted, "ice": ice_servers(), "mode": "sfu" if use_sfu else "mesh",
                    "max": cap, "bitrate": current_app.config["VOICE_BITRATE"],
                    "video_bitrate": current_app.config["VIDEO_BITRATE"], "max_cams": _max_cams(),
                    "peers": [_peer_json(p, room, allowed) for p in others]})


@bp.route("/room/<int:room_id>/voice/poll")
@login_required
def voice_poll(room_id):
    room = _voice_room(room_id)
    me = _me(room.id, request.args.get("sid"))
    me.last_seen = utcnow()
    allowed = _mic_rule(room)
    mic_ok = allowed(current_user)
    me.muted = request.args.get("muted") == "1" or not mic_ok
    net = request.args.get("net", type=int)
    me.net = min(max(net, 0), 100) if net is not None else None
    peers = [p for p in _active_peers(room.id) if p.user_id != current_user.id]
    # her camera: accepted while the room is under its limit (one already on keeps its place)
    locked = _cams_locked(room) and not _can_manage(room)
    want_cam = request.args.get("cam") == "1" and not locked
    me.cam = want_cam and (me.cam or sum(1 for p in peers if p.cam) < _max_cams())
    me.view = request.args.get("view") == "1"
    # recording: one at a time, managers only
    other = next((p for p in peers if p.rec_id), None)
    me.rec_id = _rec_param("rec") if not other and _can_manage(room) else None
    me.rec_yes = _rec_param("rec_yes")
    recorder = me if me.rec_id else other
    rec = None
    if recorder:
        rec = {"id": recorder.rec_id, "who": recorder.user.full_name, "mine": recorder is me}
        if recorder is me:      # whose voices may go into the file
            rec["yes"] = [p.user_id for p in peers if p.rec_yes == me.rec_id]
    # muted by the host is not idle: her listening time and her attendance keep counting
    from ..wheel.service import last_id
    talk = voice_beat(current_user.id, room.id, me.sid, me.muted and mic_ok, bool(peers))
    _seen(room)
    after = request.args.get("after", 0, type=int)
    signals = (VoiceSignal.query.filter(VoiceSignal.room_id == room.id, VoiceSignal.to_user_id == current_user.id,
                                        VoiceSignal.to_sid == me.sid, VoiceSignal.id > after)
               .order_by(VoiceSignal.id).limit(200).all())
    # housekeeping: handshake messages are only useful for a minute or two
    VoiceSignal.query.filter(VoiceSignal.room_id == room.id,
                             VoiceSignal.created_at < utcnow() - timedelta(minutes=2)).delete()
    db.session.commit()
    return jsonify({
        "peers": [_peer_json(p, room, allowed) for p in peers],
        "mic_allowed": mic_ok, "mics_locked": room.mics_locked,
        "chat": db.session.query(db.func.max(ChatMessage.id)).filter(ChatMessage.room_id == room.id).scalar() or 0,
        "spin": last_id(room),
        "talk_seconds": talk,
        "cam": me.cam, "cams_locked": _cams_locked(room), "cam_allowed": not locked,
        "hand": int(me.hand_at.timestamp() * 1000) if me.hand_at else 0,
        "rec": rec,
        "signals": [{"id": s.id, "from": s.from_user_id, "sid": s.from_sid, "kind": s.kind, "payload": s.payload}
                    for s in signals],
    })


@bp.route("/room/<int:room_id>/voice/signal", methods=["POST"])
@login_required
@limiter.limit("600 per minute")
def voice_signal(room_id):
    room = _voice_room(room_id)
    data = request.get_json(silent=True) or {}
    me = _me(room.id, data.get("sid"))
    kind, payload = data.get("kind"), data.get("payload")
    if kind not in SIGNAL_KINDS or not isinstance(payload, str) or len(payload) > 20000:
        abort(400)
    target = VoicePeer.query.filter_by(room_id=room.id, user_id=data.get("to"), sid=data.get("to_sid")).first()
    if not target:
        return jsonify({"ok": False}), 404
    db.session.add(VoiceSignal(room_id=room.id, from_user_id=current_user.id, from_sid=me.sid,
                               to_user_id=target.user_id, to_sid=target.sid, kind=kind, payload=payload))
    db.session.commit()
    return jsonify({"ok": True})


@bp.route("/room/<int:room_id>/voice/hand", methods=["POST"])
@login_required
@limiter.limit("60 per minute")
def voice_hand(room_id):
    """Raise or lower her hand. The host, trainers and staff can also lower another member's (after she spoke)."""
    room = _voice_room(room_id)
    data = request.get_json(silent=True) or {}
    p = _me(room.id, data.get("sid"))
    up = data.get("up") is True
    target = data.get("user")
    if target is not None and target != current_user.id:
        if up or not isinstance(target, int) or not _can_manage(room):
            abort(403)
        p = VoicePeer.query.filter_by(room_id=room.id, user_id=target).first()
        if not p:
            return jsonify({"ok": True})
    if not up:
        p.hand_at = None
    elif not p.hand_at:
        p.hand_at = utcnow()
    db.session.commit()
    return jsonify({"ok": True, "hand": int(p.hand_at.timestamp() * 1000) if p.hand_at else 0})


@bp.route("/room/<int:room_id>/voice/react", methods=["POST"])
@login_required
@limiter.limit("60 per minute")
def voice_react(room_id):
    room = _voice_room(room_id)
    data = request.get_json(silent=True) or {}
    me = _me(room.id, data.get("sid"))
    if not isinstance(data.get("e"), str) or data["e"] not in REACTIONS:
        abort(400)
    if current_user.id in _quiet(room):
        return jsonify({"error": "quiet"}), 403
    me.react, me.react_at = data["e"], utcnow()
    db.session.commit()
    return jsonify({"ok": True})


@bp.route("/room/<int:room_id>/voice/mics", methods=["POST"])
@login_required
@limiter.limit("120 per minute")
def voice_mics(room_id):
    """The host's control of the microphones: {"allow": bool} for everyone, {"user": id, "allow": bool} for one member.
    Closing takes effect by itself in every browser. Opening gives permission: a member who raised her hand asked for
    it, so hers opens at once; another one opens it herself, because nobody else may switch on a woman's microphone."""
    room = _voice_room(room_id)
    if not _runs_mics(room, current_user):
        abort(403)
    data = request.get_json(silent=True) or {}
    allow, target = data.get("allow"), data.get("user")
    if not isinstance(allow, bool) or ("user" in data and type(target) is not int):
        abort(400)
    if target is None:
        room.mics_locked = not allow
        RoomLimit.query.filter_by(room_id=room.id).update({"mic": None})
    else:
        peer = VoicePeer.query.filter_by(room_id=room.id, user_id=target).first()
        if not peer:
            abort(404)
        if _runs_mics(room, peer.user):
            abort(403)
        _limit(room, target).mic = allow
        if allow:
            peer.hand_at = None         # it is her turn now
    db.session.commit()
    return jsonify({"ok": True, "locked": room.mics_locked})


@bp.route("/room/<int:room_id>/voice/cams", methods=["POST"])
@login_required
def voice_cams(room_id):
    """The host locks or unlocks the cameras of the whole room (breakouts included)."""
    room = _voice_room(room_id)
    if not _can_manage(room):
        abort(403)
    root = room.parent or room
    root.cams_locked = (request.get_json(silent=True) or {}).get("locked") is True
    db.session.commit()
    return jsonify({"ok": True, "locked": root.cams_locked})


@bp.route("/room/<int:room_id>/voice/leave", methods=["POST"])
@login_required
def voice_leave(room_id):
    data = request.get_json(silent=True) or {}
    sid = data.get("sid")
    p = VoicePeer.query.filter_by(room_id=room_id, user_id=current_user.id, sid=sid).first()
    if p:
        _last_beat(p)
        db.session.delete(p)
        VoiceSignal.query.filter_by(room_id=room_id, to_user_id=current_user.id).delete()
    return jsonify(_practice_added(room_id, sid=sid) if sid else {"ok": True})


def _last_beat(peer):
    """She is leaving the call: count the few seconds since her last poll."""
    if peer:
        voice_beat(peer.user_id, peer.room_id, peer.sid, peer.muted,
                   any(p.user_id != peer.user_id for p in _active_peers(peer.room_id)))


def _practice_added(room_id, sid=None, since=None):
    """When she leaves the call (sid) or the room page (since = when she opened it): the minutes this session added to
    her practice time, with every time she left and came back, her new total, and any badge or title it unlocked.
    When minutes were added, the end-of-session screen is prepared (summary_url). Commits."""
    from ..journey import voice_added, refresh, fmt_hm
    from ..i18n import get_locale
    from ..models import MemberAchievement, VoiceSession
    owned = {ma.achievement_id for ma in MemberAchievement.query.filter_by(user_id=current_user.id)}
    old_rank = current_user.profile.rank if current_user.profile else None
    calls = VoiceSession.query.filter_by(user_id=current_user.id, room_id=room_id)
    calls = calls.filter_by(sid=sid) if sid else calls.filter(VoiceSession.last_beat >= since)
    # nothing to show when she was not in the call this time (or the call moved to another tab of hers)
    added = voice_added(current_user.id, room_id) // 60 if calls.first() else 0
    stats = refresh(current_user)          # new badges / title right away, not at her next visit
    db.session.flush()
    new_badges = [ma.achievement.code for ma in MemberAchievement.query.filter_by(user_id=current_user.id)
                  if ma.achievement_id not in owned]
    new_rank = current_user.profile.rank if current_user.profile else None
    lang = get_locale()
    res = {"ok": True, "added": added, "total": stats["minutes"],
           "text": t("voice.added", added=fmt_hm(added, lang), total=fmt_hm(stats["minutes"], lang)) if added else ""}
    if added:
        gained = new_rank if old_rank and new_rank != old_rank else None
        prev = cookie.get("gc_done") or {}
        if prev.get("room") == room_id and int(utcnow().timestamp()) - int(prev.get("at", 0)) < SUMMARY_FRESH:
            # she left this session before and came back: keep what she earned then on the final screen
            new_badges = list(dict.fromkeys((prev.get("badges") or []) + new_badges))
            gained = gained or prev.get("rank")
        cookie["gc_done"] = {"room": room_id, "added": added, "badges": new_badges,
                             "rank": gained,
                             "at": int(utcnow().timestamp())}
        res["summary_url"] = url_for("practice.well_done")
    db.session.commit()
    return res


SUMMARY_FRESH = 6 * 3600   # seconds the end-of-session screen stays available after she leaves


@bp.route("/well-done")
@login_required
def well_done():
    """The end-of-session screen: her name, the minutes this session added, her new total, her weekly goal,
    any badge or title she just earned and how close the next one is."""
    from ..journey import practice_time, contribution, badge_progress, next_badge, rank_for, shows_rank
    d = cookie.get("gc_done")
    if not d or int(utcnow().timestamp()) - int(d.get("at", 0)) > SUMMARY_FRESH:
        return redirect(url_for("practice.index"))
    room = db.session.get(PracticeRoom, d.get("room"))
    from ..models import Event
    ev = Event.query.filter_by(room_id=(room.parent_id or room.id)).first() if room else None
    stats = contribution(current_user)
    badges = badge_progress(current_user, stats)
    new = [b for b in badges if b["code"] in (d.get("badges") or [])]
    nb = next_badge(badges)
    return render_template("practice/well_done.html", added=int(d.get("added") or 0), tm=practice_time(current_user),
                           room=room, title=(ev.title if ev else (room.title if room else "")),
                           new_badges=new, next_badge=nb, new_rank=d.get("rank"),
                           rank=rank_for(stats) if shows_rank(current_user) else None)



# ---------------------------------------------------------------- media-server (SFU) mode
# The browser never sees the app secret or another member's session: it asks this server, which checks the room
# and talks to the SFU. Each member publishes ONE audio track, and one video
# track if she turns her camera on; the others subscribe to them (video only if they want to see it).
def _sfu_me(room_id):
    if not sfu.enabled():
        abort(404)
    room = _voice_room(room_id)
    data = request.get_json(silent=True) or {}
    me = _me(room.id, data.get("sid"))
    if not me.sfu_pub or not me.sfu_sub:
        abort(409)
    return room, me, data


def _sfu_reply(fn):
    try:
        return jsonify(fn())
    except sfu.SfuError as exc:
        current_app.logger.warning("SFU call failed: %s", exc)
        return jsonify({"error": "media"}), 502


@bp.route("/room/<int:room_id>/voice/sfu/push", methods=["POST"])
@login_required
@limiter.limit("60 per minute")
def sfu_push(room_id):
    room, me, data = _sfu_me(room_id)
    sdp, mid = data.get("sdp"), str(data.get("mid") or "")
    if not isinstance(sdp, str) or len(sdp) > 60000 or not mid or len(mid) > 8:
        abort(400)
    cam = data.get("kind") == "cam"
    if cam and (not me.cam or (_cams_locked(room) and not _can_manage(room))):
        abort(409)      # the room's camera limit (voice_poll) said no
    name = f"{'c' if cam else 'u'}{current_user.id}-{me.sid}"

    def go():
        out = sfu.call("POST", f"/sessions/{me.sfu_pub}/tracks/new", {
            "sessionDescription": {"type": "offer", "sdp": sdp},
            "tracks": [{"location": "local", "mid": mid, "trackName": name}]})
        if cam:
            me.cam_track = name
        else:
            me.track_name = name
        db.session.commit()
        return {"sessionDescription": out.get("sessionDescription"), "tracks": out.get("tracks", [])}
    return _sfu_reply(go)


@bp.route("/room/<int:room_id>/voice/sfu/pull", methods=["POST"])
@login_required
@limiter.limit("120 per minute")
def sfu_pull(room_id):
    room, me, data = _sfu_me(room_id)
    ids = [i for i in (data.get("users") or []) if isinstance(i, int)][:50]
    cams = [i for i in (data.get("cams") or []) if isinstance(i, int)][:50]
    targets = []        # (peer, track name, is it her camera?)
    for p in _active_peers(room.id):
        if p.user_id == current_user.id:
            continue
        if p.user_id in ids and p.track_name:
            targets.append((p, p.track_name, False))
        if p.user_id in cams and p.cam and p.cam_track:
            targets.append((p, p.cam_track, True))
    if not targets:
        return jsonify({"tracks": [], "map": {}})

    def go():
        out = sfu.call("POST", f"/sessions/{me.sfu_sub}/tracks/new", {
            "tracks": [{"location": "remote", "sessionId": p.sfu_pub, "trackName": name} for p, name, _ in targets]})
        return {"sessionDescription": out.get("sessionDescription"),
                "requiresImmediateRenegotiation": out.get("requiresImmediateRenegotiation", False),
                "tracks": [{k: t.get(k) for k in ("mid", "trackName", "errorCode")} for t in out.get("tracks", [])],
                "map": {name: {"id": p.user_id, "sid": p.sid, "cam": cam} for p, name, cam in targets}}
    return _sfu_reply(go)


@bp.route("/room/<int:room_id>/voice/sfu/renegotiate", methods=["POST"])
@login_required
@limiter.limit("120 per minute")
def sfu_renegotiate(room_id):
    room, me, data = _sfu_me(room_id)
    sdp = data.get("sdp")
    if not isinstance(sdp, str) or len(sdp) > 60000:
        abort(400)
    return _sfu_reply(lambda: sfu.call("PUT", f"/sessions/{me.sfu_sub}/renegotiate",
                                       {"sessionDescription": {"type": "answer", "sdp": sdp}}) and {"ok": True})


@bp.route("/room/<int:room_id>/voice/sfu/close", methods=["POST"])
@login_required
@limiter.limit("120 per minute")
def sfu_close(room_id):
    room, me, data = _sfu_me(room_id)
    mids = [str(m) for m in (data.get("mids") or []) if isinstance(m, (str, int))][:50]
    if not mids:
        return jsonify({"ok": True})
    return _sfu_reply(lambda: sfu.call("PUT", f"/sessions/{me.sfu_sub}/tracks/close",
                                       {"tracks": [{"mid": m} for m in mids], "force": True}) and {"ok": True})
from . import screen, player, files  # noqa: E402,F401  (light screen sharing; watching a lesson together; attached files)
