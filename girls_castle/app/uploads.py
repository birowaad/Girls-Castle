import mimetypes
import os
import uuid

from flask import current_app, send_from_directory, abort
from werkzeug.utils import secure_filename


def save_upload(file_storage):
    """Validate extension, randomize the name, store outside the public static folder.
    With Cloudflare R2 set up the file goes there, so it survives restarts on hosts without a lasting disk."""
    if not file_storage or not file_storage.filename:
        return None
    name = secure_filename(file_storage.filename)
    ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
    if ext not in current_app.config["ALLOWED_UPLOADS"]:
        raise ValueError("v.file_type")
    folder = current_app.config["UPLOAD_FOLDER"]
    os.makedirs(folder, exist_ok=True)
    stored = f"{uuid.uuid4().hex}.{ext}"
    path = os.path.join(folder, stored)
    file_storage.save(path)
    from .storage import r2_configured, get_storage
    if r2_configured():
        try:
            get_storage("r2").put_file(path, stored, _mime(stored))   # moves it off the disk
        except Exception as exc:  # noqa: BLE001 — keep the disk copy rather than lose the upload
            current_app.logger.warning("R2 upload failed, kept on disk: %s", exc)
    return stored


def _mime(name):
    return mimetypes.guess_type(name)[0] or "application/octet-stream"


def serve_upload(stored, as_attachment=True):
    """Send a file saved by save_upload: from the disk if it is there, otherwise from R2 (short-lived link)."""
    folder = current_app.config["UPLOAD_FOLDER"]
    if stored and os.path.exists(os.path.join(folder, os.path.basename(stored))):
        return send_from_directory(folder, stored, as_attachment=as_attachment)
    from .storage import r2_configured, get_storage, KEY_RE
    if stored and KEY_RE.match(stored) and r2_configured():
        return get_storage("r2").serve(stored, _mime(stored), download_name=stored, as_attachment=as_attachment)
    abort(404)
