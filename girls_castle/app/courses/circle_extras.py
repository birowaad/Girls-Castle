"""What a message can carry besides its text, in the course groups (circle.py) and the castle community
(community/hall.py): one light picture, a short voice note, a poll, and mentions; and the highlights of the week.

Made for slow connections: the phone shrinks the picture before sending (static/js/circle.js), the server stores a small
WEBP without the photo's hidden data (place, phone), and a voice note is mono at 32 kbit/s (about 0.25 MB a minute) in a
format every phone plays, iPhones too. Pictures load only when she scrolls to them, sound only when she presses play.
Private like the message itself: a file is sent only through `circle_file`, after the same check as its message, and it
is deleted with the message.
"""
import io
import os
import re
import tempfile
import uuid
from datetime import timedelta

from flask import abort, request
from flask_login import current_user
from jinja2.utils import urlize
from markupsafe import Markup, escape
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import joinedload

from ..extensions import db
from ..models import CircleMention, CirclePollOption, CirclePost, CircleReaction, CircleVote
from ..models.base import utcnow

PHOTO_SIDE = 1080
PHOTO_MAX_BYTES = 8 * 1024 * 1024
VOICE_SECONDS = 120
VOICE_MAX_BYTES = 6 * 1024 * 1024
POLL_MAX = 4
OPTION_MAX = 80
MENTIONS_MAX = 10
NAMES_MAX = 60
TOP_DAYS = 7
TOP_COUNT = 3
TOP_MIN = 2            # one reaction alone is not a highlight


class Extras:
    """The picture, voice note and poll sent with the form, checked and ready, or `error` (a translation key)."""

    def __init__(self, poll=True):
        self.error = self.photo = self.voice = None
        self.options = _options() if poll else []
        try:
            f = request.files.get("photo")
            if f and f.filename:
                self.photo = _photo(f)
            f = request.files.get("voice")
            if f and f.filename:
                self.voice = _voice(f)
        except ValueError as exc:
            self.error = str(exc)
        if len(self.options) == 1:
            self.error = self.error or "circle.poll_two"

    def __bool__(self):
        """A picture or a voice note stands alone; a poll needs its question."""
        return bool(self.photo or self.voice)

    def attach(self, post):
        """Store the files and fill in the new message. Returns [(storage name, key)] to delete if saving fails."""
        from ..storage import get_storage
        stored = []
        store = get_storage()
        if self.photo:
            data, post.image_w, post.image_h = self.photo
            post.image_key, post.image_store = f"{uuid.uuid4().hex}.webp", store.name
            store.put_bytes(data, post.image_key, "image/webp")
            stored.append((store.name, post.image_key))
        if self.voice:
            data, ext, post.audio_seconds = self.voice
            post.audio_key, post.audio_store = f"{uuid.uuid4().hex}.{ext}", store.name
            store.put_bytes(data, post.audio_key, _mime(post.audio_key))
            stored.append((store.name, post.audio_key))
        post.options = [CirclePollOption(position=n, text=text) for n, text in enumerate(self.options)]
        return stored


def _options():
    """The poll's answers: the filled boxes, without repeats."""
    out = []
    for text in request.form.getlist("option")[:POLL_MAX]:
        text = " ".join(text.split())[:OPTION_MAX]
        if text and text not in out:
            out.append(text)
    return out


def _photo(f):
    from PIL import Image, ImageOps
    raw = f.read(PHOTO_MAX_BYTES + 1)
    if len(raw) > PHOTO_MAX_BYTES:
        raise ValueError("circle.photo_big")
    try:
        with Image.open(io.BytesIO(raw)) as img:
            if img.format not in ("JPEG", "PNG", "WEBP", "MPO"):
                raise ValueError
            img = ImageOps.exif_transpose(img)
            if img.mode in ("RGBA", "LA", "P"):        # a see-through picture on white, not on black
                img = img.convert("RGBA")
                paper = Image.new("RGBA", img.size, "white")
                paper.alpha_composite(img)
                img = paper
            img = img.convert("RGB")
            img.thumbnail((PHOTO_SIDE, PHOTO_SIDE), Image.LANCZOS)
            out = io.BytesIO()
            img.save(out, "WEBP", quality=72, method=4)
    except Exception:  # noqa: BLE001  (Pillow raises many kinds of errors for a broken or hostile file)
        raise ValueError("circle.photo_bad")
    return out.getvalue(), img.width, img.height


def _voice(f):
    """(bytes, extension, seconds). The length is measured here, not taken from the phone."""
    from ..media import _convert_audio, _rm, probe_duration
    from .recording import extension
    ext = extension(f)
    if not ext:
        raise ValueError("circle.voice_bad")
    raw = f.read(VOICE_MAX_BYTES + 1)
    if len(raw) > VOICE_MAX_BYTES:
        raise ValueError("circle.voice_long")
    fd, src = tempfile.mkstemp(suffix="." + ext)
    out = None
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(raw)
        out = _convert_audio(src, bitrate="32k")
        seconds = probe_duration(out) if out else None
        if not out or seconds is None:
            raise ValueError("circle.voice_bad")
        if seconds > VOICE_SECONDS + 5:
            raise ValueError("circle.voice_long")
        with open(out, "rb") as fh:
            return fh.read(), "m4a", max(1, seconds)
    finally:
        _rm(src)
        _rm(out)


# ---- the files ----
def _mime(key):
    return "image/webp" if key.endswith(".webp") else "audio/mp4"


def files_of(posts):
    """[(storage name, key)] of these messages: read them before the rows go, remove() them after the commit."""
    return [(store or "local", key) for p in posts
            for store, key in ((p.image_store, p.image_key), (p.audio_store, p.audio_key)) if key]


def remove(files):
    from .recording import remove as drop
    for store, key in files:
        drop(store, key)


def serve(post, what):
    from ..storage import get_storage
    store, key = (post.image_store, post.image_key) if what == "photo" else (post.audio_store, post.audio_key)
    if not key:
        abort(404)
    resp = get_storage(store or "local").serve(key, _mime(key))
    resp.headers["Cache-Control"] = "private, max-age=3600"      # not downloaded again each time she opens the page
    return resp


# ---- polls ----
def poll_of(post):
    """{"rows": [(option, votes, percent)], "total", "mine"} or None. Who chose what is never shown to anyone."""
    if not post.options:
        return None
    counts, mine = {}, None
    for v in post.votes:
        counts[v.option_id] = counts.get(v.option_id, 0) + 1
        if v.user_id == current_user.id:
            mine = v.option_id
    total = len(post.votes)
    return {"rows": [(o, counts.get(o.id, 0), round(100 * counts.get(o.id, 0) / total) if total else 0) for o in post.options],
            "total": total, "mine": mine}


def vote(post, option_id):
    """One vote each; choosing another answer moves it. False = this answer is not in this poll."""
    if option_id not in {o.id for o in post.options}:
        return False
    post_id, me = post.id, current_user.id
    for attempt in range(2):
        row = CircleVote.query.filter_by(post_id=post_id, user_id=me).first()
        if row:
            row.option_id = option_id
        else:
            db.session.add(CircleVote(post_id=post_id, user_id=me, option_id=option_id))
        try:
            db.session.commit()
            return True
        except IntegrityError:         # two presses arrived together
            db.session.rollback()
            if attempt:
                raise


# ---- mentions ----
def names(batch_id, also=()):
    """[(id, name)] she can mention: whoever has a visible message here, newest first (and `also`: the trainers of a
    group). Never a list of all the members, so a student who has not written stays unseen."""
    last = db.func.max(CirclePost.id)
    ids = [uid for uid, _ in db.session.query(CirclePost.author_id, last)
           .filter(CirclePost.batch_id == batch_id, CirclePost.is_hidden.is_(False))
           .group_by(CirclePost.author_id).order_by(last.desc()).limit(NAMES_MAX)]
    from ..models import User
    wanted = [*also, *(i for i in ids if i not in also)]
    people = {u.id: u for u in User.query.filter(User.id.in_(wanted), User.is_active_account.is_(True))}
    return [(i, people[i].full_name) for i in wanted if i in people and i != current_user.id]


def _pattern(people):
    """Finds "@Name"; the longest name first, so "Sara Ali" is not taken for "Sara"."""
    found = "|".join(re.escape(n) for n in sorted({n for n in people if n}, key=len, reverse=True))
    return re.compile(rf"@({found})(?!\w)") if found else None


def add_mentions(post, allowed):
    """Keep who is mentioned in the text, out of `allowed` [(id, name)]. Returns their ids."""
    pattern = _pattern([n for _, n in allowed])
    said = set(pattern.findall(post.body)) if pattern else set()
    ids = [i for i, n in allowed if n in said and i != post.author_id][:MENTIONS_MAX]
    post.mentions = [CircleMention(user_id=i) for i in ids]
    return ids


def rich(post):
    """The text, safe to show: links to press, and the mentioned names marked."""
    pattern = _pattern([m.user.full_name for m in post.mentions])
    mine = {m.user.full_name for m in post.mentions if m.user_id == current_user.id}
    out, at = [], 0
    for m in pattern.finditer(post.body) if pattern else ():
        out.append(_links(post.body[at:m.start()]))
        out.append(Markup('<b class="circle-at{}"><bdi>@{}</bdi></b>').format(" is-me" if m[1] in mine else "", escape(m[1])))
        at = m.end()
    out.append(_links(post.body[at:]))
    return Markup("").join(out)


def _links(text):
    return Markup(urlize(text, trim_url_limit=60, rel="nofollow noopener", target="_blank"))


# ---- the highlights of the week ----
def top_week(batch_id):
    """The messages of the last 7 days that the others answered and reacted to most: [(post, reactions, replies)]."""
    here = (CirclePost.batch_id == batch_id, CirclePost.is_hidden.is_(False))
    recent = CirclePost.query.filter(*here, CirclePost.parent_id.is_(None), CirclePost.is_pinned.is_(False),
                                     CirclePost.created_at >= utcnow() - timedelta(days=TOP_DAYS))
    author = dict(recent.with_entities(CirclePost.id, CirclePost.author_id))
    if not author:
        return []
    ids, hearts, answers = list(author), {}, {}
    for pid, uid in db.session.query(CircleReaction.post_id, CircleReaction.user_id).filter(CircleReaction.post_id.in_(ids)):
        if uid != author[pid]:
            hearts[pid] = hearts.get(pid, 0) + 1
    for pid, uid in db.session.query(CirclePost.parent_id, CirclePost.author_id).filter(*here, CirclePost.parent_id.in_(ids)):
        if uid != author[pid]:
            answers[pid] = answers.get(pid, 0) + 1
    score = {i: hearts.get(i, 0) + 2 * answers.get(i, 0) for i in ids}
    best = sorted((i for i in ids if score[i] >= TOP_MIN), key=lambda i: (score[i], i), reverse=True)[:TOP_COUNT]
    posts = {p.id: p for p in CirclePost.query.options(joinedload(CirclePost.author)).filter(CirclePost.id.in_(best))}
    return [(posts[i], hearts.get(i, 0), answers.get(i, 0)) for i in best]
