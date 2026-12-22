"""Watch a lesson together in a practice room.

The video never goes through the call: each member's phone loads it straight from its source (YouTube, or the
lesson's own file), and the room shares only "which lesson, playing or paused, at which second". So it is as clear as
watching alone, it adapts to each member's own network, and it costs the room a few bytes.

Who starts it: the room's host, trainers and staff; in a partner call, either partner. Whoever started it leads: her
play / pause / jump moves everyone. The others press "Watch with the group" first (phones do not allow sound without
a tap, and nothing is downloaded before that).

What can be played:
- any YouTube link;
- lessons of the free courses the person starting it can open (never from a tower that is still closed to her);
- in a paid course's own room (partner call, batch live session, course session): that course's lessons.
A paid lesson is never offered in an open room, and in a course session its viewers need the course too.

The room page learns about changes from /screen/state, the one small poll it already makes (static/js/screen-lite.js).
"""
from datetime import timedelta

from flask import request, jsonify, abort
from flask_login import login_required, current_user

from ..extensions import db, limiter
from ..i18n import get_locale
from ..models import PracticeRoom, RoomPlayer, RoomMember, Event, Lesson, LessonFile, Program, Batch, youtube_id
from ..models.base import utcnow
from .routes import bp, _room_allowed, _can_manage

STALE = timedelta(hours=3)      # a lesson nobody touched for this long is over
MAX_POS = 12 * 3600
DIRECT = (".mp4", ".webm")


def can_start(room):
    root = room.parent or room
    return _can_manage(room) or root.kind == "pair"


def _room(room_id):
    room = db.get_or_404(PracticeRoom, room_id)
    if not _room_allowed(room) or not room.is_open:
        abort(403)
    if not _can_manage(room) and not RoomMember.query.filter_by(room_id=room.id, user_id=current_user.id).first():
        abort(403)
    return room


def _room_program_id(room):
    """The course this room belongs to (partner call, live session, course session), or None for an open room."""
    root = room.parent or room
    if root.batch_id:
        batch = db.session.get(Batch, root.batch_id)
        return batch.program_id if batch else None
    ev = Event.query.filter(Event.room_id == root.id, Event.program_id.isnot(None)).first()
    return ev.program_id if ev else None


def _allowed_here(program, room):
    """May this course's lessons be played in this room by the current member?"""
    from ..courses.routes import can_view_course
    from ..towers import tower_link_on
    if not can_view_course(program):
        return False
    if program.is_free:
        return tower_link_on(program.tower, current_user)
    return program.id == _room_program_id(room)


def _source(ls):
    """(kind, ref) of a lesson's playable video or audio, or None."""
    for f in ls.ready_files():
        if f.kind in ("video", "audio") and f.key:
            return "file", str(f.id)
    vid = youtube_id(ls.video_url) or ls.youtube_id()
    if vid:
        return "yt", vid
    url = ls.video_url or ""
    if url.startswith("https://") and url.lower().split("?")[0].endswith(DIRECT):
        return "url", url
    return None


def playable_lessons(room):
    """[(course name, [lessons])] offered in this room's picker."""
    lang, own = get_locale(), _room_program_id(room)
    out = []
    for p in Program.query.filter(Program.is_published.is_(True)).order_by(Program.id):
        if (not p.is_free and p.id != own) or not _allowed_here(p, room):
            continue
        rows = [ls for m in p.modules for ls in m.lessons if ls.is_released() and ls.slot != "live" and _source(ls)]
        if rows:
            out.append((p.t("name", lang), rows, p.id == own))
    out.sort(key=lambda x: not x[2])      # the room's own course first
    return [(name, rows) for name, rows, _ in out]


def _active(pl):
    return pl is not None and pl.kind is not None and pl.updated_at >= utcnow() - STALE


def position(pl):
    pos = pl.position or 0
    if pl.playing:
        pos += (utcnow() - pl.updated_at).total_seconds()
    return round(max(pos, 0), 1)


def player_state(room):
    """What the room page needs to follow the lesson; sent inside /screen/state."""
    pl = db.session.get(RoomPlayer, room.id)
    if not _active(pl):
        return {"on": False}
    src = pl.ref
    media = pl.kind
    if pl.kind == "file":
        lf = db.session.get(LessonFile, int(pl.ref))
        if lf is None:
            return {"on": False}
        media = lf.kind
        src = f"/practice/room/{room.id}/player/file/{lf.id}"
    elif pl.kind == "url":
        media = "video"
    return {"on": True, "v": pl.version, "media": media, "src": src, "title": pl.title, "playing": pl.playing,
            "pos": position(pl), "mine": pl.user_id == current_user.id, "who": pl.user.first_name}


@bp.route("/room/<int:room_id>/player", methods=["POST"])
@login_required
@limiter.limit("20 per minute")
def player_start(room_id):
    """Start a lesson for the whole room: {"lesson_id": 12} or {"url": "https://youtu.be/..."}."""
    room = _room(room_id)
    if not can_start(room):
        abort(403)
    data = request.get_json(silent=True) or {}
    lid = data.get("lesson_id")
    if isinstance(lid, int) and not isinstance(lid, bool):
        ls = db.session.get(Lesson, lid)
        if ls is None or not ls.is_released() or ls.slot == "live" or not _allowed_here(ls.module.program, room):
            abort(403)
        found = _source(ls)
        if not found:
            return jsonify({"error": "no_video"}), 400
        kind, ref = found
        title = ls.t("title", get_locale())
    else:
        url = data.get("url")
        vid = youtube_id(url[:500]) if isinstance(url, str) else None
        if not vid:
            return jsonify({"error": "bad_link"}), 400
        kind, ref, title = "yt", vid, "YouTube"
    pl = db.session.get(RoomPlayer, room.id)
    if pl is None:
        pl = RoomPlayer(room_id=room.id, version=0)
        db.session.add(pl)
    pl.user_id, pl.kind, pl.ref, pl.title = current_user.id, kind, ref, title[:200]
    pl.playing, pl.position, pl.updated_at, pl.version = False, 0, utcnow(), (pl.version or 0) + 1
    db.session.commit()
    return jsonify({"ok": True, "player": player_state(room)})


@bp.route("/room/<int:room_id>/player/control", methods=["POST"])
@login_required
@limiter.limit("120 per minute")
def player_control(room_id):
    """The leader pressed play / pause or jumped: {"v": 3, "playing": true, "pos": 42.5}."""
    room = _room(room_id)
    pl = db.session.get(RoomPlayer, room.id)
    data = request.get_json(silent=True) or {}
    pos = data.get("pos")
    if not _active(pl) or pl.user_id != current_user.id or data.get("v") != pl.version:
        return jsonify({"error": "gone"}), 409      # another lesson was started, or this one was stopped
    if isinstance(pos, bool) or not isinstance(pos, (int, float)) or not 0 <= pos <= MAX_POS:
        abort(400)
    pl.playing, pl.position, pl.updated_at = bool(data.get("playing")), float(pos), utcnow()
    pl.version += 1
    db.session.commit()
    return jsonify({"ok": True, "v": pl.version})


@bp.route("/room/<int:room_id>/player/stop", methods=["POST"])
@login_required
def player_stop(room_id):
    room = _room(room_id)
    pl = db.session.get(RoomPlayer, room.id)
    if pl and pl.kind:
        if pl.user_id != current_user.id and not _can_manage(room):
            abort(403)
        pl.kind = pl.ref = None
        pl.playing, pl.version, pl.updated_at = False, pl.version + 1, utcnow()
        db.session.commit()
    return jsonify({"ok": True})


@bp.route("/room/<int:room_id>/player/file/<int:file_id>")
@login_required
def player_file(room_id, file_id):
    """The lesson file being played now, only for the women in this room and only while it is on."""
    from ..courses.routes import _private, can_view_course
    from ..storage import get_storage
    room = _room(room_id)
    pl = db.session.get(RoomPlayer, room.id)
    if not _active(pl) or pl.kind != "file" or pl.ref != str(file_id):
        abort(404)
    lf = db.get_or_404(LessonFile, file_id)
    if lf.lesson is None or lf.status != "ready" or not lf.key:
        abort(404)
    program = lf.lesson.module.program
    if not program.is_free and not can_view_course(program):
        abort(403)
    return _private(get_storage(lf.storage).serve(lf.key, lf.mime, download_name=f"lesson-{lf.lesson_id}",
                                                  as_attachment=False))
