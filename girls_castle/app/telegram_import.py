"""Reading a Telegram Desktop export (Export chat history → JSON) of the course channel.

The export folder holds result.json plus sub-folders (video_files/, voice_messages/, files/, photos/ …).
We read result.json on the server; the admin's browser then uploads the media files it names."""
import json
import re
from datetime import datetime

from .media import EXTENSIONS, split_name

HOLD_DATE = datetime(2099, 1, 1)  # "hidden until scheduled": the auto-scheduler treats it as an upcoming lesson
TASK_WORDS = re.compile(r"(واجب|مهمة|مهمّة|تمرين|تكليف|homework|assignment|task|exercise)", re.I)
MEDIA_TYPES = {"video_file": "video", "video_message": "video", "animation": "video",
               "voice_message": "audio", "audio_file": "audio"}
SKIP_TYPES = {"sticker"}


class ImportError_(ValueError):
    pass


def flatten_text(text):
    if isinstance(text, str):
        return text
    if isinstance(text, list):
        return "".join(part if isinstance(part, str) else str(part.get("text", "")) for part in text)
    return ""


def _kind(rel, media_type, mime):
    if media_type in SKIP_TYPES:
        return None
    if media_type in MEDIA_TYPES:
        return MEDIA_TYPES[media_type]
    _, ext = split_name(rel or "")
    for kind, exts in EXTENSIONS.items():
        if ext in exts:
            return kind
    if mime == "application/pdf":
        return "pdf"
    return "other"


def parse_export(raw):
    """raw: bytes of result.json. Returns {"name": channel name, "items": [...]}; raises ImportError_."""
    try:
        data = json.loads(raw.decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise ImportError_("tgi.bad_json")
    if not isinstance(data, dict) or not isinstance(data.get("messages"), list):
        raise ImportError_("tgi.not_export")
    items = []
    for m in data["messages"]:
        if not isinstance(m, dict) or m.get("type") != "message":
            continue
        text = flatten_text(m.get("text")).strip()
        files = []
        rel = m.get("photo") or m.get("file")
        if rel:
            media_type = m.get("media_type") if m.get("file") else "photo"
            kind = "image" if m.get("photo") else _kind(rel, media_type, m.get("mime_type"))
            if kind:
                missing = rel.startswith("(") or "not included" in rel.lower()
                name = m.get("file_name") or (split_name(rel)[0] if not missing else "")
                files.append({"rel": None if missing else rel.replace("\\", "/").lstrip("./"),
                              "kind": kind, "name": name[:200], "mime": m.get("mime_type"),
                              "duration": m.get("duration_seconds"), "excluded": missing,
                              "size": m.get("file_size")})
        if not text and not files:
            continue
        items.append({"id": m.get("id"), "date": m.get("date"), "text": text[:20000], "files": files})
    if not items:
        raise ImportError_("tgi.no_posts")
    return {"name": (data.get("name") or "")[:200], "items": items}


def _when(item):
    try:
        return datetime.fromisoformat(item.get("date") or "")
    except (TypeError, ValueError):
        return None


def group_items(items, merge=True, window_minutes=15):
    """Turn posts into lessons. With merge, media posted without text right after a post joins that lesson
    (Telegram sends an album or 'text, then the video' as separate messages)."""
    lessons = []
    for it in items:
        prev = lessons[-1] if lessons else None
        if (merge and prev and not it["text"] and it["files"] and _when(it) and prev["when"]
                and 0 <= (_when(it) - prev["when"]).total_seconds() <= window_minutes * 60):
            prev["files"] += it["files"]
            prev["ids"].append(it["id"])
            prev["when"] = _when(it)
            continue
        lessons.append({"ids": [it["id"]], "text": it["text"], "files": list(it["files"]),
                        "when": _when(it), "date": it.get("date")})
    return lessons


def lesson_title(text, n, lang):
    for line in (text or "").splitlines():
        line = re.sub(r"#\S+", "", line).strip(" -–—*_:•\t")
        if len(line) >= 3:
            return line[:120]
    return f"الدرس {n}" if lang == "ar" else f"Lesson {n}"


def lesson_kind(group):
    kinds = {f["kind"] for f in group["files"]}
    if "video" in kinds:
        return "video"
    if TASK_WORDS.search(group["text"] or ""):
        return "task"
    return "reading"


def dumps(parsed):
    return json.dumps(parsed, ensure_ascii=False)


def loads(text):
    return json.loads(text)
