"""Admin side of on-platform course content: chunked uploads, lesson files, the Telegram importer and signatures."""
import fcntl
import json
import os
import re
import threading
import time

from flask import (render_template, request, redirect, url_for, flash, abort, jsonify, current_app, Response)
from flask_login import current_user

from ..decorators import role_required
from ..extensions import db
from ..i18n import translate as t
from ..media import MediaError, kind_for, prepare, store_prepared, split_name
from ..models import (Lesson, LessonFile, CourseModule, Program, Instructor, TelegramImport, Book,
                      SUPER_ADMIN, ADMIN, TRAINER)
from ..models.base import utcnow
from ..storage import get_storage, collect_keys, delete_keys, LocalStorage
from .routes import bp, _can_manage_program, _confirm

STAFF = (SUPER_ADMIN, ADMIN)
ALL_STAFF = (SUPER_ADMIN, ADMIN, TRAINER)
UID_RE = re.compile(r"^[a-f0-9]{32}$")
_processing = threading.BoundedSemaphore(1)   # one heavy conversion at a time on a small server


# ---------------------------------------------------------------- helpers
def _tmp_dir():
    path = current_app.config.get("MEDIA_TMP") or os.path.join(current_app.config["UPLOAD_FOLDER"], "_parts")
    os.makedirs(path, exist_ok=True)
    return path


def _meta_path(uid):
    if not UID_RE.match(uid or ""):
        abort(404)
    return os.path.join(_tmp_dir(), uid + ".json")


def _part_path(uid):
    return os.path.join(_tmp_dir(), uid + ".part")


def _load_meta(uid):
    try:
        with open(_meta_path(uid), encoding="utf-8") as fh:
            meta = json.load(fh)
    except FileNotFoundError:
        abort(404)
    if meta.get("user_id") != current_user.id:
        abort(403)
    return meta


def _part_size(uid):
    try:
        return os.path.getsize(_part_path(uid))
    except FileNotFoundError:
        return 0


def _drop_upload(uid):
    for p in (_meta_path(uid), _part_path(uid)):
        try:
            os.remove(p)
        except FileNotFoundError:
            pass


def _clean_stale(max_age_hours=48):
    cutoff = time.time() - max_age_hours * 3600
    folder = _tmp_dir()
    for name in os.listdir(folder):
        p = os.path.join(folder, name)
        try:
            if os.path.getmtime(p) < cutoff:
                os.remove(p)
        except OSError:
            pass


def _lesson_for_staff(lesson_id):
    ls = db.get_or_404(Lesson, lesson_id)
    if not _can_manage_program(ls.module.program):
        abort(403)
    return ls


def _err(key, status=400):
    return jsonify({"error": t(key)}), status


def _expire_stale(lf, minutes=45):
    """A file stuck in "processing" (the server restarted mid-conversion) becomes "failed" so it can be uploaded again."""
    if lf.status == "processing" and lf.updated_at and (utcnow() - lf.updated_at).total_seconds() > minutes * 60:
        lf.status, lf.error = "failed", "media.interrupted"
        db.session.commit()
    return lf


def _file_json(lf):
    return {"id": lf.id, "status": lf.status, "kind": lf.kind, "name": lf.original_name, "size": lf.size,
            "pages": lf.pages, "error": t(lf.error) if lf.error else None}


# ---------------------------------------------------------------- chunked upload
@bp.route("/media/init", methods=["POST"])
@role_required(*ALL_STAFF)
def media_init():
    """Start (or resume) an upload. Body: {lesson_id or book_id, filename, size, file_id?}."""
    data = request.get_json(silent=True) or {}
    book = None
    if data.get("book_id"):
        book = db.get_or_404(Book, int(data["book_id"]))   # every staff member and trainer may manage books
        owner = {"book_id": book.id}
    else:
        ls = _lesson_for_staff(int(data.get("lesson_id") or 0))
        owner = {"lesson_id": ls.id}
    file_id = data.get("file_id")
    if file_id:
        lf = db.get_or_404(LessonFile, int(file_id))
        if (lf.book_id != book.id) if book else (lf.lesson_id != ls.id):
            abort(403)
    name, _ = split_name(data.get("filename"))
    try:
        kind, ext = kind_for(name)
    except MediaError as e:
        return _err(str(e))
    if book and kind != "pdf":
        return _err("club.pdf_only")
    if book and not book.rights:
        return _err("club.rights_first")
    try:
        size = int(data.get("size") or 0)
    except (TypeError, ValueError):
        size = 0
    max_bytes = current_app.config["MEDIA_MAX_MB"] * 1024 * 1024
    if size <= 0 or size > max_bytes:
        return _err("media.too_big")
    store = get_storage()
    if isinstance(store, LocalStorage):
        free = store.free_bytes()
        if free is not None and free - size * 2.2 < 150 * 1024 * 1024:   # room for the part + converted copy
            return _err("media.no_space", 507)
    _clean_stale()
    uid = os.urandom(16).hex()
    meta = dict(owner, user_id=current_user.id, file_id=int(file_id) if file_id else None,
                filename=name, size=size, kind=kind, created=time.time())
    with open(_meta_path(uid), "w", encoding="utf-8") as fh:
        json.dump(meta, fh)
    open(_part_path(uid), "wb").close()
    return jsonify({"upload_id": uid, "received": 0,
                    "chunk": current_app.config["MEDIA_CHUNK_MB"] * 1024 * 1024})


@bp.route("/media/up/<uid>", methods=["GET"])
@role_required(*ALL_STAFF)
def media_status(uid):
    meta = _load_meta(uid)
    return jsonify({"received": _part_size(uid), "size": meta["size"]})


@bp.route("/media/up/<uid>", methods=["POST"])
@role_required(*ALL_STAFF)
def media_chunk(uid):
    """Append one chunk. ?offset= must equal the bytes already received (409 tells the browser where to resume)."""
    meta = _load_meta(uid)
    try:
        offset = int(request.args.get("offset", "-1"))
    except ValueError:
        abort(400)
    body = request.get_data(cache=False)
    if not body or len(body) > current_app.config["MEDIA_CHUNK_MB"] * 1024 * 1024:
        abort(400)
    with open(_part_path(uid), "ab") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX)
        try:
            have = fh.seek(0, os.SEEK_END)
            if have != offset:
                return jsonify({"received": have}), 409
            if have + len(body) > meta["size"]:
                _drop_upload(uid)
                return _err("media.size_mismatch")
            fh.write(body)
            fh.flush()
            have += len(body)
        finally:
            fcntl.flock(fh, fcntl.LOCK_UN)
    return jsonify({"received": have})


def _process(app, file_id, part, filename, replaced):
    """Convert + store in the background (keeps the request short; Render stops requests after 30 s)."""
    with app.app_context():
        with _processing:
            lf = db.session.get(LessonFile, file_id)
            if not lf:
                return
            try:
                if lf.book_id:
                    prepared = prepare(part, filename, max_pages=app.config.get("BOOK_PDF_MAX_PAGES", 600), page_width=1000)
                else:
                    prepared = prepare(part, filename)
                store_prepared(lf, prepared, get_storage())
            except MediaError as e:
                lf.status, lf.error = "failed", str(e)
                try:
                    os.remove(part)
                except FileNotFoundError:
                    pass
            except Exception:  # noqa: BLE001
                app.logger.exception("media processing failed for file %s", file_id)
                lf.status, lf.error = "failed", "media.store_failed"
            if lf.status == "ready" and lf.book_id:
                # a book keeps one PDF: the earlier one goes once the new one is ready
                old = LessonFile.query.filter(LessonFile.book_id == lf.book_id, LessonFile.id != lf.id).all()
                replaced = list(replaced) + collect_keys(old)
                for f in old:
                    db.session.delete(f)
            db.session.commit()
            if lf.status == "ready" and replaced:
                delete_keys(replaced)


@bp.route("/media/up/<uid>/complete", methods=["POST"])
@role_required(*ALL_STAFF)
def media_complete(uid):
    meta = _load_meta(uid)
    if _part_size(uid) != meta["size"]:
        return _err("media.size_mismatch")
    if meta.get("book_id"):
        book = db.get_or_404(Book, meta["book_id"])
        if meta.get("file_id"):
            lf = db.get_or_404(LessonFile, meta["file_id"])
            if lf.book_id != book.id:
                abort(403)
            replaced = collect_keys([lf]) if lf.status == "ready" else []
        else:
            lf = LessonFile(book_id=book.id)   # takes the old PDF's place once it is ready (see _process)
            replaced = []
    else:
        ls = _lesson_for_staff(meta["lesson_id"])
        if meta.get("file_id"):
            lf = db.get_or_404(LessonFile, meta["file_id"])
            if lf.lesson_id != ls.id:
                abort(403)
            replaced = collect_keys([lf]) if lf.status == "ready" else []
        else:
            lf = LessonFile(lesson_id=ls.id, position=max([f.position for f in ls.files] or [0]) + 1)
            replaced = []
    lf.kind, lf.original_name, lf.size = meta["kind"], meta["filename"], meta["size"]
    lf.status, lf.error, lf.uploaded_by_id = "processing", None, current_user.id
    db.session.add(lf)
    db.session.commit()
    # hand the finished part to the worker under a new name so a retry of this request cannot reuse it
    work = _part_path(uid) + ".work"
    os.replace(_part_path(uid), work)
    try:
        os.remove(_meta_path(uid))
    except FileNotFoundError:
        pass
    app = current_app._get_current_object()
    if app.config.get("MEDIA_SYNC"):
        _process(app, lf.id, work, meta["filename"], replaced)
        db.session.refresh(lf)
    else:
        threading.Thread(target=_process, args=(app, lf.id, work, meta["filename"], replaced), daemon=True).start()
    return jsonify({"file": _file_json(lf)})


@bp.route("/media/file/<int:file_id>")
@role_required(*ALL_STAFF)
def media_file_status(file_id):
    lf = db.get_or_404(LessonFile, file_id)
    if not lf.book_id:
        _lesson_for_staff(lf.lesson_id)
    return jsonify({"file": _file_json(_expire_stale(lf))})


# ---------------------------------------------------------------- lesson files
@bp.route("/lesson-files/<int:file_id>/<action>", methods=["POST"])
@role_required(*ALL_STAFF)
def lesson_file_action(file_id, action):
    _confirm()
    lf = db.get_or_404(LessonFile, file_id)
    if not lf.lesson_id:
        abort(404)   # a book's PDF is managed on the book's admin page
    ls = _lesson_for_staff(lf.lesson_id)
    program = ls.module.program
    if action == "delete":
        keys = collect_keys([lf])
        db.session.delete(lf)
        db.session.commit()
        delete_keys(keys)
    elif action == "download":
        lf.allow_download = not lf.allow_download
        db.session.commit()
    elif action in ("up", "down"):
        files = list(ls.files)
        i = files.index(lf)
        j = i - 1 if action == "up" else i + 1
        if 0 <= j < len(files):
            files[i], files[j] = files[j], files[i]
        for n, f in enumerate(files, start=1):
            f.position = n
        db.session.commit()
    else:
        abort(400)
    flash(t("flash.saved"), "success")
    back = request.form.get("back") or ""
    if back.startswith("/admin/programs/") and "//" not in back:    # the weekly plan sends people back to itself
        return redirect(back)
    return redirect(url_for("admin.content", program_id=program.id, edit=ls.id) + "#lesson-files")


@bp.route("/lesson-files/<int:file_id>/text", methods=["POST"])
@role_required(*ALL_STAFF)
def lesson_file_text(file_id):
    """Trainers edit the readable text of a file: the PDF's text, a transcript of a voice note or video,
    or a description of a picture. Members (and screen readers) see it on the lesson page."""
    _confirm()
    lf = db.get_or_404(LessonFile, file_id)
    if not lf.lesson_id:
        abort(404)
    ls = _lesson_for_staff(lf.lesson_id)
    lf.text = (request.form.get("text") or "").strip()[:200_000] or None
    db.session.commit()
    flash(t("flash.saved"), "success")
    return redirect(url_for("admin.content", program_id=ls.module.program.id, edit=ls.id) + "#lesson-files")


# ---------------------------------------------------------------- Telegram importer
@bp.route("/programs/<int:program_id>/telegram", methods=["POST"])
@role_required(*ALL_STAFF)
def telegram_upload(program_id):
    from ..telegram_import import parse_export, dumps, ImportError_
    _confirm()
    program = db.get_or_404(Program, program_id)
    if not _can_manage_program(program):
        abort(403)
    f = request.files.get("export")
    if not f or not f.filename or not f.filename.lower().endswith(".json"):
        flash(t("tgi.pick_json"), "error")
        return redirect(url_for("admin.content", program_id=program.id) + "#telegram")
    try:
        parsed = parse_export(f.read())
    except ImportError_ as e:
        flash(t(str(e)), "error")
        return redirect(url_for("admin.content", program_id=program.id) + "#telegram")
    imp = TelegramImport(program_id=program.id, created_by_id=current_user.id, channel_name=parsed["name"],
                         items=dumps(parsed))
    db.session.add(imp)
    db.session.commit()
    return redirect(url_for("admin.telegram_preview", import_id=imp.id))


def _import_for_staff(import_id):
    imp = db.get_or_404(TelegramImport, import_id)
    if not _can_manage_program(imp.program):
        abort(403)
    return imp


@bp.route("/telegram/<int:import_id>", methods=["GET", "POST"])
@role_required(*ALL_STAFF)
def telegram_preview(import_id):
    from ..telegram_import import loads, dumps, group_items, lesson_title, lesson_kind, HOLD_DATE
    imp = _import_for_staff(import_id)
    data = loads(imp.items)
    if imp.status == "created":
        return redirect(url_for("admin.telegram_media", import_id=imp.id))
    merge = (request.values.get("merge", "1") == "1")
    groups = group_items(data["items"], merge=merge)
    program = imp.program
    if request.method == "POST":
        _confirm()
        f = request.form
        chosen = {int(x) for x in f.getlist("include") if x.isdigit()}
        if not chosen:
            flash(t("tgi.none_chosen"), "error")
            return redirect(request.url)
        module = None
        if f.get("module_id") and f["module_id"] != "new":
            module = db.session.get(CourseModule, f.get("module_id", type=int))
            if not module or module.program_id != program.id:
                abort(400)
        else:
            title_ar = (f.get("new_module_ar") or imp.channel_name or "محتوى القناة").strip()[:200]
            title_en = (f.get("new_module_en") or imp.channel_name or "Channel content").strip()[:200]
            module = CourseModule(program_id=program.id, title_ar=title_ar, title_en=title_en,
                                  position=len(program.modules) + 1)
            db.session.add(module)
            db.session.flush()
        release = f.get("release") if f.get("release") in ("hold", "now", "dates") else "hold"
        pos = max([ls.position for ls in module.lessons] or [0])
        created = []
        for idx, g in enumerate(groups):
            if idx not in chosen:
                continue
            pos += 1
            n = len(created) + 1
            ls = Lesson(module_id=module.id, position=pos, kind=lesson_kind(g),
                        title_ar=lesson_title(g["text"], n, "ar"), title_en=lesson_title(g["text"], n, "en"),
                        body_ar=g["text"] or None, body_en=g["text"] or None)
            if release == "hold":
                ls.publish_at, ls.release_notified = HOLD_DATE, False
            elif release == "dates" and g["when"]:
                ls.publish_at = g["when"]
                ls.release_notified = True          # old posts: no flood of notifications
            else:
                ls.publish_at, ls.release_notified = None, True
            db.session.add(ls)
            db.session.flush()
            for fpos, fi in enumerate(g["files"], start=1):
                if fi["kind"] not in ("video", "audio", "pdf", "image", "doc"):
                    continue
                db.session.add(LessonFile(lesson_id=ls.id, kind=fi["kind"], status="missing", position=fpos,
                                          source_ref=fi["rel"], original_name=fi["name"] or None,
                                          size=fi.get("size"), duration=fi.get("duration"),
                                          error=None if fi["rel"] else "tgi.not_in_export"))
            created.append(ls.id)
        data["lesson_ids"] = created
        imp.items = dumps(data)
        imp.status, imp.lessons_created = "created", len(created)
        db.session.commit()
        flash(t("tgi.created", n=len(created)), "success")
        return redirect(url_for("admin.telegram_media", import_id=imp.id))
    rows = []
    for idx, g in enumerate(groups):
        rows.append({"idx": idx, "title": lesson_title(g["text"], idx + 1, "ar"), "kind": lesson_kind(g),
                     "date": g["date"], "text": (g["text"] or "")[:220], "files": g["files"]})
    totals = {"posts": len(data["items"]), "lessons": len(groups),
              "files": sum(len(g["files"]) for g in groups),
              "missing": sum(1 for g in groups for fi in g["files"] if fi["excluded"])}
    return render_template("admin/telegram_import.html", imp=imp, program=program, rows=rows, merge=merge,
                           totals=totals)


@bp.route("/telegram/<int:import_id>/media")
@role_required(*ALL_STAFF)
def telegram_media(import_id):
    from ..telegram_import import loads
    imp = _import_for_staff(import_id)
    ids = loads(imp.items).get("lesson_ids") or []
    files = (LessonFile.query.filter(LessonFile.lesson_id.in_(ids)).order_by(LessonFile.lesson_id, LessonFile.position).all()
             if ids else [])
    for lf in files:
        _expire_stale(lf)
    return render_template("admin/telegram_media.html", imp=imp, program=imp.program, files=files,
                           max_mb=current_app.config["MEDIA_MAX_MB"])


# ---------------------------------------------------------------- signatures
def _instructor_for_staff(instructor_id):
    ins = db.get_or_404(Instructor, instructor_id)
    if not (current_user.has_role(*STAFF) or (ins.user_id and ins.user_id == current_user.id)):
        abort(403)
    return ins


@bp.route("/signatures", methods=["GET", "POST"])
@role_required(*ALL_STAFF)
def signatures():
    from ..signatures import process_signature
    is_staff = current_user.has_role(*STAFF)
    if request.method == "POST":
        _confirm()
        f = request.form
        action = f.get("action")
        if action == "upload":
            ins = _instructor_for_staff(f.get("instructor_id", type=int))
            if not f.get("consent"):
                flash(t("sig.consent_needed"), "error")
                return redirect(url_for("admin.signatures") + f"#ins{ins.id}")
            file = request.files.get("signature")
            if not file or not file.filename:
                flash(t("sig.pick_file"), "error")
                return redirect(url_for("admin.signatures") + f"#ins{ins.id}")
            try:
                ins.signature = process_signature(file)
            except ValueError as e:
                flash(t(str(e)), "error")
                return redirect(url_for("admin.signatures") + f"#ins{ins.id}")
            ins.signature_at, ins.signature_by_id = utcnow(), current_user.id
        elif action == "remove":
            ins = _instructor_for_staff(f.get("instructor_id", type=int))
            ins.signature, ins.signature_at, ins.signature_by_id = None, None, None
        elif action == "founder" and is_staff:
            target = f.get("instructor_id", type=int)
            for ins in Instructor.query.all():
                ins.is_founder = (ins.id == target)
        elif action == "lead" and is_staff:
            program = db.get_or_404(Program, f.get("program_id", type=int))
            iid = f.get("instructor_id", type=int)
            program.lead_instructor_id = iid if iid and db.session.get(Instructor, iid) else None
        else:
            abort(403 if action in ("founder", "lead") else 400)
        db.session.commit()
        flash(t("flash.saved"), "success")
        return redirect(url_for("admin.signatures"))
    q = Instructor.query.order_by(Instructor.display_name)
    instructors = q.all() if is_staff else q.filter(Instructor.user_id == current_user.id).all()
    programs = Program.query.order_by(Program.sort_order).all() if is_staff else []
    return render_template("admin/signatures.html", instructors=instructors, programs=programs, is_staff=is_staff,
                           all_instructors=Instructor.query.order_by(Instructor.display_name).all() if is_staff else [])


@bp.route("/signatures/<int:instructor_id>.png")
@role_required(*ALL_STAFF)
def signature_image(instructor_id):
    ins = _instructor_for_staff(instructor_id)
    if not ins.signature:
        abort(404)
    return Response(ins.signature, mimetype="image/png", headers={"Cache-Control": "private, no-store"})
