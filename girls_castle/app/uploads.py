import os
import uuid

from flask import current_app
from werkzeug.utils import secure_filename


def save_upload(file_storage):
    """Validate extension, randomize the name, store outside the public static folder."""
    if not file_storage or not file_storage.filename:
        return None
    name = secure_filename(file_storage.filename)
    ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
    if ext not in current_app.config["ALLOWED_UPLOADS"]:
        raise ValueError("v.file_type")
    folder = current_app.config["UPLOAD_FOLDER"]
    os.makedirs(folder, exist_ok=True)
    stored = f"{uuid.uuid4().hex}.{ext}"
    file_storage.save(os.path.join(folder, stored))
    return stored
