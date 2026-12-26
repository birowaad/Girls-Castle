"""Files attached to an event or a session room (worksheets, slides, pictures).

A file belongs to the room; an event's files are its room's files, so the same list shows on the event page and inside
the session, breakout rooms included. The host, trainers and staff attach and delete (also after the session, for
notes). Who can open them: the members who booked the event or joined the room, checked on every request.

Stored like course media (app/storage.py: the server disk, or Cloudflare R2 when set up) under a random name.
Pictures are made smaller and lose their metadata (a phone photo can carry the place it was taken). Only file types
that cannot run code are accepted, and the content must match the type.
"""
import io
import re
import uuid
import zipfile
from datetime import timedelta

from flask import request, jsonify, abort, flash, redirect, url_for, render_template
from flask_login import login_required, current_user

from ..events.audience import invited
from ..extensions import db, limiter
from ..forms import ConfirmForm
from ..i18n import translate as t
from ..models import PracticeRoom, RoomFile, RoomMember, Event, EventRSVP
from ..models.base import utcnow
from .routes import bp, _room_allowed, _can_manage

MAX_MB = 9                       # below MAX_CONTENT_LENGTH (10 MB for the whole request)
MAX_BYTES = MAX_MB * 1024 * 1024
MAX_FILES = 10                   # per event / room
KEEP_DAYS = 30                   # ordinary rooms (no event, no course) after they close
IMAGE_MAX_SIDE = 1800            # a photographed page stays readable
IMAGE_MAX_PIXELS = 60_000_000
IMAGES = {"jpg", "jpeg", "png", "webp"}
OFFICE = {"docx": "word/", "pptx": "ppt/", "xlsx": "xl/"}
MIMES = {"pdf": "application/pdf", "jpg": "image/jpeg",
         "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
         "pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
         "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"}
ACCEPT = ",".join("." + e for e in sorted(IMAGES | {"pdf"} | set(OFFICE)))


def _small_image(raw):
    from PIL import Image, ImageOps
    try:
        img = Image.open(io.BytesIO(raw))
        if img.width * img.height > IMAGE_MAX_PIXELS:
            raise ValueError("files.too_big")
        img = ImageOps.exif_transpose(img)
        img.thumbnail((IMAGE_MAX_SIDE, IMAGE_MAX_SIDE), Image.LANCZOS)
        if img.mode in ("RGBA", "LA", "P", "PA"):       # see-through parts become white, not black
            img = img.convert("RGBA")
            page = Image.new("RGB", img.size, "white")
            page.paste(img, mask=img.getchannel("A"))
            img = page
        out = io.BytesIO()
        img.convert("RGB").save(out, "JPEG", quality=80, optimize=True, progressive=True)
    except (OSError, SyntaxError, Image.DecompressionBombError):
        raise ValueError("files.bad_file")
    return out.getvalue()


def _is_office(raw, folder):
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            return any(n.startswith(folder) for n in z.namelist())
    except (zipfile.BadZipFile, ValueError, OSError):
        return False


def prepare(upload):
    """Check an uploaded file. Returns (display name, extension, bytes); raises ValueError(translation key)."""
    raw_name = re.split(r"[\\/]", (upload.filename if upload else "") or "")[-1]
    raw_name = " ".join("".join(c if c.isprintable() else " " for c in raw_name).split())
    stem, dot, ext = raw_name.rpartition(".")
    ext = ext.lower()
    if not raw_name:
        raise ValueError("files.none_chosen")
    if not dot or ext not in IMAGES | {"pdf"} | set(OFFICE):
        raise ValueError("files.bad_type")
    raw = upload.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise ValueError("files.too_big")
    if ext in IMAGES:
        raw, ext = _small_image(raw), "jpg"
    elif not (raw.startswith(b"%PDF-") if ext == "pdf" else _is_office(raw, OFFICE[ext])):
        raise ValueError("files.bad_file")
    return f"{stem[:140] or 'file'}.{ext}", ext, raw


def can_open(root):
    """Attendees only: she booked the event, is in the batch it is for, or joined the room (or one of its breakouts)."""
    if not current_user.is_authenticated:
        return False
    if _can_manage(root):
        return True
    if not _room_allowed(root):
        return False
    if root.kind:        # a course's private room: _room_allowed already means her pair or her batch
        return True
    ev = Event.query.filter_by(room_id=root.id).first()
    if ev and invited(ev, current_user):        # a student of the batch the event is for: no booking needed
        return True
    booked = (EventRSVP.query.join(Event, Event.id == EventRSVP.event_id)
              .filter(Event.room_id == root.id, EventRSVP.user_id == current_user.id).first())
    return bool(booked or RoomMember.query.filter(RoomMember.user_id == current_user.id,
                                                  RoomMember.room_id.in_([root.id] + [b.id for b in root.breakouts])).first())


def panel(room):
    """What partials/room_files.html needs, for the event page and the room page."""
    root = room.parent or room
    return {"room": root, "files": root.files, "can_open": can_open(root), "accept": ACCEPT, "max_mb": MAX_MB,
            "can_manage": current_user.is_authenticated and _can_manage(root), "version": version(root.id)}


def version(root_id):
    """Changes whenever a file is added or deleted; the room's chat poll carries it, so open pages refresh the list."""
    n, last = db.session.query(db.func.count(RoomFile.id), db.func.max(RoomFile.id)).filter_by(room_id=root_id).one()
    return f"{n}-{last or 0}"


def attach(upload, rooms):
    """Check a file and attach it to these rooms (the dates of a weekly series share one stored copy). Commits.
    Raises ValueError(translation key)."""
    from ..storage import get_storage, delete_keys
    rooms = [r for r in rooms if len(r.files) < MAX_FILES]
    if not rooms:
        raise ValueError("files.too_many")
    name, ext, raw = prepare(upload)
    store, key = get_storage(), f"{uuid.uuid4().hex}.{ext}"
    store.put_bytes(raw, key, MIMES[ext])
    for r in rooms:
        db.session.add(RoomFile(room_id=r.id, user_id=current_user.id, name=name, ext=ext, size=len(raw),
                                storage=store.name, key=key))
    try:
        db.session.commit()
    except Exception:
        db.session.rollback()
        delete_keys([(store.name, [key])])      # no row points at it
        raise


def attach_from_form(rooms):
    """The optional file of the schedule / edit event form. The event itself is already saved, so a file that is
    refused only leaves a message."""
    upload = request.files.get("file")
    if not upload or not upload.filename:
        return
    try:
        attach(upload, [r for r in rooms if r])
    except ValueError as exc:
        flash(t("files.not_attached") + " " + t(str(exc), mb=MAX_MB, n=MAX_FILES), "error")


def free(keys):
    """Delete stored files after the commit, except those another date of the series still uses."""
    from ..storage import delete_keys
    names = [k for _, ks in keys for k in ks]
    used = {k for (k,) in db.session.query(RoomFile.key).filter(RoomFile.key.in_(names))} if names else set()
    delete_keys([(store, [k for k in ks if k not in used]) for store, ks in keys])


def drop_files(room):
    """Delete the room's file rows. Returns what to pass to free() once the change is committed."""
    keys = [(f.storage, [f.key]) for f in room.files]
    room.files = []
    return keys


def purge_old(now=None):
    """Files of ordinary rooms KEEP_DAYS after they were added, once the room is closed. An event's files stay with it."""
    rows = (RoomFile.query.join(PracticeRoom, PracticeRoom.id == RoomFile.room_id)
            .filter(PracticeRoom.is_open.is_(False), PracticeRoom.kind.is_(None),
                    RoomFile.created_at < (now or utcnow()) - timedelta(days=KEEP_DAYS),
                    ~db.session.query(Event.id).filter(Event.room_id == PracticeRoom.id).exists()).all())
    keys = [(f.storage, [f.key]) for f in rows]
    for f in rows:
        db.session.delete(f)
    db.session.commit()
    free(keys)
    return len(rows)


def _root(room_id):
    room = db.get_or_404(PracticeRoom, room_id)
    return room.parent or room


def _list(root):
    resp = jsonify({"html": render_template("partials/_room_files_list.html", fp=panel(root), confirm=ConfirmForm()),
                    "v": version(root.id), "n": len(root.files)})
    resp.headers["Cache-Control"] = "no-store"
    return resp


def _done(root, message, category, status=200):
    """The page's script gets JSON; without it the form goes back to the page it was sent from."""
    if request.headers.get("X-Requested-With") == "fetch":
        return _list(root) if category != "error" else (jsonify({"error": message}), status)
    flash(message, category)
    ev = Event.query.filter_by(room_id=root.id).first() if request.form.get("from") == "event" else None
    return redirect((url_for("events.detail", event_id=ev.id) if ev else url_for("practice.room", room_id=root.id)) + "#files")


@bp.route("/room/<int:room_id>/files")
@login_required
def room_files(room_id):
    root = _root(room_id)
    if not can_open(root):
        abort(403)
    return _list(root)


@bp.route("/room/<int:room_id>/files", methods=["POST"])
@login_required
@limiter.limit("40 per hour")
def file_add(room_id):
    root = _root(room_id)
    if not _can_manage(root) or not _room_allowed(root):
        abort(403)
    if not ConfirmForm().validate_on_submit():
        abort(400)
    try:
        attach(request.files.get("file"), [root])
    except ValueError as exc:
        return _done(root, t(str(exc), mb=MAX_MB, n=MAX_FILES), "error", 400)
    db.session.refresh(root)
    return _done(root, t("files.added"), "success")


@bp.route("/room/<int:room_id>/files/<int:file_id>")
@login_required
def file_open(room_id, file_id):
    from ..courses.routes import _private
    from ..storage import get_storage
    root = _root(room_id)
    f = db.get_or_404(RoomFile, file_id)
    if f.room_id != root.id:
        abort(404)
    if not can_open(root):
        abort(403)
    return _private(get_storage(f.storage).serve(f.key, MIMES[f.ext], download_name=f.name,
                                                 as_attachment=f.ext in OFFICE or request.args.get("dl") == "1"))


@bp.route("/room/<int:room_id>/files/<int:file_id>/delete", methods=["POST"])
@login_required
def file_delete(room_id, file_id):
    root = _root(room_id)
    f = db.get_or_404(RoomFile, file_id)
    if f.room_id != root.id:
        abort(404)
    if not _can_manage(root) or not ConfirmForm().validate_on_submit():
        abort(403)
    keys = [(f.storage, [f.key])]
    db.session.delete(f)
    db.session.commit()
    free(keys)
    db.session.refresh(root)
    return _done(root, t("flash.deleted"), "info")
