"""The coach's ears and voice on our own server (deploy/coach-voice/server.py): every phone hears the same warm female
voice, and speech is understood without the browser's own recognition (which iPhones and some browsers lack).

Who gets it is the admin's choice (Admin > Members > Coach's voice, no restart needed):
  off    everyone uses the phone's own recognition and voice (the way it worked before)
  staff  trial: only admins and trainers use the server voice
  all    every member
Whatever the choice, the page falls back to the phone's recognition and voice when the service is not installed, not
answering, busy, or the network is too weak. A recording is never stored: it is turned into text and dropped."""
import json
import re
import time
import urllib.error
import urllib.request

from flask import Response, abort, current_app, g, jsonify, request, url_for
from flask_login import current_user

from ..decorators import member_access_required
from ..extensions import db, limiter
from ..models import CoachMessage, SiteSetting
from .routes import MAX_ANSWER, bp

MODES = ("off", "staff", "all")
MODE_KEY, VOICE_KEY = "coach_voice_mode", "coach_voice_name"
VOICES = {"af_heart": "Heart", "af_bella": "Bella", "bf_emma": "Emma"}     # names known to the voice service
DEFAULT_MODE, DEFAULT_VOICE = "staff", "af_heart"
SAMPLE = "Hello! I'm Coach Castle. Take your time, and tell me about your day."
SPEED = 0.92                        # a little slower than normal, for learners
MAX_AUDIO = 6 * 1024 * 1024
HEALTH_SECONDS = 20                 # how long one "is it up?" answer is trusted
_health = {"at": -1e9, "ok": False, "url": None}


class VoiceError(Exception):
    """The service could not do it now (down, busy, bad recording): the page uses the phone instead."""


def _setting(key, allowed, default):
    cache = g.setdefault("_coach_voice", {})
    if key not in cache:
        row = db.session.get(SiteSetting, key)
        cache[key] = row.value if row is not None and row.value in allowed else default
    return cache[key]


def mode():
    return _setting(MODE_KEY, MODES, DEFAULT_MODE)


def voice_name():
    return _setting(VOICE_KEY, VOICES, DEFAULT_VOICE)


def save(new_mode, new_voice):
    for key, value, allowed in ((MODE_KEY, new_mode, MODES), (VOICE_KEY, new_voice, VOICES)):
        if value not in allowed:
            continue
        row = db.session.get(SiteSetting, key)
        if row is None:
            db.session.add(SiteSetting(key=key, value=value))
        else:
            row.value = value
    g.pop("_coach_voice", None)


def _call(path, body=None, kind="application/json", timeout=25):
    base = (current_app.config.get("COACH_VOICE_URL") or "").rstrip("/")
    if not base:
        raise VoiceError("not installed")
    req = urllib.request.Request(base + path, data=body, headers={"Content-Type": kind} if body is not None else {})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.read()
    except (urllib.error.URLError, OSError) as exc:
        raise VoiceError(str(exc)) from exc


def healthy():
    """Is the voice service installed and answering? Asked at most every HEALTH_SECONDS per worker."""
    url = current_app.config.get("COACH_VOICE_URL")
    if not url:
        return False
    if _health["url"] != url or time.monotonic() - _health["at"] > HEALTH_SECONDS:
        try:
            ok = bool(json.loads(_call("/health", timeout=1)).get("ok"))
        except (VoiceError, ValueError):
            ok = False
        _health.update(at=time.monotonic(), ok=ok, url=url)
    return _health["ok"]


def allowed(user):
    """The admin's choice covers this user (the service itself may still be down)."""
    m = mode()
    return m == "all" or (m == "staff" and user.has_role("super_admin", "admin", "trainer"))


def on_for(user):
    return allowed(user) and healthy()


def sentences(text):
    """What the coach says aloud, in short parts: the first one plays while the next is being made. Arabic hints stay
    on the screen (the voice speaks English only)."""
    text = re.sub(r"[(\[][^()\[\]]*[\u0600-\u06FF][^()\[\]]*[)\]]", " ", text or "")
    text = re.sub(r"[\u0600-\u06FF]+|[*_#`~]|[\U0001F000-\U0001FAFF\u2600-\u27BF\uFE0F]", " ", text)
    out = []
    for part in re.split(r"(?<=[.!?])\s+", re.sub(r"\s+", " ", text).strip()):
        if not re.search(r"[A-Za-z0-9]", part):
            continue
        if out and len(out[-1]) < 25 and len(out[-1]) + len(part) < 160:       # "Oh, nice!" goes with what follows
            out[-1] += " " + part
        else:
            out.append(part[:600])
    return out


def urls_for(message):
    """The spoken parts of a coach message, [{"url", "text"}] ([] when this member uses her phone's voice). The text
    lets the phone's own voice take over in the middle."""
    if message is None or not on_for(current_user):
        return []
    return [{"url": url_for("coach.speech", message_id=message.id, part=i, v=voice_name()), "text": s}
            for i, s in enumerate(sentences(message.body))]


def speak(text, name):
    return _call("/tts", json.dumps({"text": text, "voice": name, "speed": SPEED}).encode())


def sound(data):
    r = Response(data, mimetype="audio/mpeg")
    r.headers["Cache-Control"] = "private, max-age=86400"
    return r


@bp.route("/coach/speech/<int:message_id>/<int:part>.mp3")
@member_access_required
@limiter.limit("90 per minute")
def speech(message_id, part):
    """One sentence of a coach message, spoken. Only the coach's own words to this member can be asked for."""
    m = CoachMessage.query.filter_by(id=message_id, user_id=current_user.id, role="coach").first_or_404()
    if not allowed(current_user):
        abort(404)
    parts = sentences(m.body)
    if part >= len(parts):
        abort(404)
    name = request.args.get("v")
    name, text = (name if name in VOICES else voice_name()), parts[part]
    db.session.remove()                 # do not hold a database connection while the voice is being made
    try:
        return sound(speak(text, name))
    except VoiceError as exc:
        current_app.logger.warning("Coach voice (speech): %s", exc)
        return jsonify({"error": "voice"}), 503


@bp.route("/coach/transcribe", methods=["POST"])
@member_access_required
@limiter.limit("20 per minute")
def transcribe():
    """Her recording -> text for the answer box (she reads it and presses Send). Nothing is stored."""
    if not allowed(current_user):
        abort(404)
    f = request.files.get("audio")
    data = f.read(MAX_AUDIO + 1) if f else b""
    if not data or len(data) > MAX_AUDIO:
        abort(400)
    db.session.remove()
    try:
        d = json.loads(_call("/stt", data, "application/octet-stream", timeout=75))
    except (VoiceError, ValueError) as exc:
        current_app.logger.warning("Coach voice (transcribe): %s", exc)
        return jsonify({"error": "voice"}), 503
    return jsonify({"text": str(d.get("text") or "").strip()[:MAX_ANSWER]})
