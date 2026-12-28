"""Voice recordings sent in for course tasks (the weekly presentation, the daily challenge).

The browser records with MediaRecorder at a low bit rate (about 24 kbit/s, ~0.2 MB a minute, fine on slow networks)
and sends one small file. It is stored like course media (app/storage.py: the server disk, or Cloudflare R2 when set
up) under a random name, and only she and the course's trainers can play it. Recordings are deleted 30 days after
her batch ends (purge_old, run from the background loop and `flask purge-recordings`); the length stays.
"""
import uuid
from datetime import date, timedelta

from flask import current_app

from ..extensions import db

MAX_BYTES = 9 * 1024 * 1024
MAX_SECONDS = 30 * 60
KEEP_DAYS = 30            # after her batch ends
FREE_KEEP_DAYS = 90       # courses without batches (Tower 2): after she sent it
TYPES = {"audio/webm": "webm", "audio/ogg": "ogg", "audio/mp4": "m4a", "audio/x-m4a": "m4a", "audio/aac": "m4a",
         "audio/mpeg": "mp3", "audio/wav": "wav", "video/webm": "webm", "video/mp4": "m4a"}
MIMES = {"webm": "audio/webm", "ogg": "audio/ogg", "m4a": "audio/mp4", "mp3": "audio/mpeg", "wav": "audio/wav"}


def length(seconds):
    """90 -> "1:30"."""
    return "%d:%02d" % divmod(int(seconds or 0), 60)


def extension(file_storage):
    mime = (file_storage.mimetype or "").split(";")[0].strip().lower()
    if mime in TYPES:
        return TYPES[mime]
    name = (file_storage.filename or "").lower()
    ext = name.rsplit(".", 1)[-1] if "." in name else ""
    return ext if ext in MIMES else None


def save(prog, file_storage, seconds):
    """Store her recording on the progress row (replacing an older one). Raises ValueError(translation key)."""
    from ..storage import get_storage
    from . import summary_score
    ext = extension(file_storage) if file_storage else None
    if not ext:
        raise ValueError("rec.bad_file")
    data = file_storage.read(MAX_BYTES + 1)
    if not data or len(data) > MAX_BYTES:
        raise ValueError("rec.too_big" if data else "rec.bad_file")
    seconds = max(0, min(MAX_SECONDS, int(seconds or 0)))
    # the length comes from her browser: a file far too small for it is refused (about 1 kB a second is the floor)
    if len(data) < seconds * 400:
        raise ValueError("rec.bad_file")
    store = get_storage()
    key = f"{uuid.uuid4().hex}.{ext}"
    store.put_bytes(data, key, MIMES[ext])
    old = (prog.audio_store, prog.audio_key)
    prog.audio_key, prog.audio_store, prog.audio_seconds = key, store.name, seconds
    summary_score.drop(prog)
    if old[1]:
        remove(*old)
    return prog


def withdraw(prog):
    """Her sent recording is deleted so that she sends a new one: the task goes back to "not done", so the points and
    the activity it added are taken back until the new recording arrives, and a mark goes with the recording it was for.
    The caller has checked who may do it: she herself while it is unmarked and the task is open, or the team
    (admin/recording_routes.py). Commits, then deletes the file."""
    from ..cheers import forget
    from ..models import ProgressRecord
    from . import summary_score
    old = (prog.audio_store, prog.audio_key)
    if prog.status == "completed":
        row = (ProgressRecord.query.filter_by(user_id=prog.user_id, kind="activity", note=f"Lesson: {prog.lesson.title_en}")
               .order_by(ProgressRecord.id.desc()).first())
        if row:       # written by courses.routes._save_progress; sending again writes a new one
            db.session.delete(row)
    prog.status, prog.completed_at, prog.is_late = "started", None, False
    prog.audio_key = prog.audio_store = prog.audio_seconds = None
    prog.teacher_score = prog.teacher_feedback = prog.graded_at = prog.graded_by_id = None
    summary_score.drop(prog)
    forget(prog)
    db.session.commit()
    remove(*old)


def drop_file(prog):
    """Delete only the voice (and its text): the finished task, its length, points and mark stay, as when a recording
    reaches its end date (purge_old). Commits, then deletes the file."""
    from . import summary_score
    old = (prog.audio_store, prog.audio_key)
    prog.audio_key = prog.audio_store = None
    summary_score.forget([prog.id])
    db.session.commit()
    remove(*old)


def remove(store_name, key):
    from ..storage import get_storage
    try:
        get_storage(store_name or "local").delete(key)
    except Exception as exc:  # noqa: BLE001 — a failed clean-up must not break the page
        current_app.logger.warning("Recording delete failed: %s", exc)


def serve(prog):
    from ..storage import get_storage
    ext = prog.audio_key.rsplit(".", 1)[-1]
    return get_storage(prog.audio_store or "local").serve(prog.audio_key, MIMES.get(ext, "audio/webm"))


def _batch_end(user_id, program_id):
    from ..models import Enrollment, Batch
    ends = [b.end_date for b in Batch.query.join(Enrollment, Enrollment.batch_id == Batch.id)
            .filter(Enrollment.user_id == user_id, Batch.program_id == program_id)]
    return max(ends) if ends else None


def purge_old(today=None):
    """Delete recordings whose batch ended more than KEEP_DAYS ago. Returns how many were deleted."""
    from ..models import LessonProgress, Lesson, CourseModule
    from . import summary_score
    today = today or date.today()
    rows = (LessonProgress.query.join(Lesson, Lesson.id == LessonProgress.lesson_id)
            .join(CourseModule, CourseModule.id == Lesson.module_id)
            .filter(LessonProgress.audio_key.isnot(None))
            .with_entities(LessonProgress, CourseModule.program_id).all())
    gone, ids = [], []
    for prog, program_id in rows:
        end = _batch_end(prog.user_id, program_id)
        sent = (prog.completed_at or prog.updated_at or prog.created_at)
        if end:
            old = end + timedelta(days=KEEP_DAYS) < today
        else:
            old = bool(sent) and sent.date() + timedelta(days=FREE_KEEP_DAYS) < today
        if old:
            gone.append((prog.audio_store, prog.audio_key))
            ids.append(prog.id)
            prog.audio_key = prog.audio_store = None
    summary_score.forget(ids)
    db.session.commit()
    for store_name, key in gone:
        remove(store_name, key)
    return len(gone)
