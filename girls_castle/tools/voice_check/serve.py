"""Local server for the two-browser voice-call checks (call.js, video.js, tools.js, mic.js and coach.js in this folder). Creates a throwaway SQLite DB with
three members in one open practice room, with one short lesson video, and serves on 127.0.0.1:5055. Never point it at the live database.
To check the media-server mode, start tools/fake_sfu.py and set SFU_APP_ID, SFU_APP_SECRET (any value) and
SFU_API_BASE=http://127.0.0.1:5070/v1 before starting this."""
import os
import shutil
import subprocess
import sys
import tempfile
from datetime import timedelta

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, ROOT)
DB = os.path.join(tempfile.gettempdir(), "gc_voice_check.db")
MEDIA = os.path.join(tempfile.gettempdir(), "gc_voice_check_media")
os.environ["DATABASE_URL"] = "sqlite:///" + DB

from config import Config  # noqa: E402


class C(Config):
    WTF_CSRF_ENABLED = False
    RATELIMIT_ENABLED = False
    HUMAN_CHECK = False
    SECRET_KEY = "voice-check"
    UPLOAD_FOLDER = MEDIA
    SQLALCHEMY_DATABASE_URI = "sqlite:///" + DB
    SESSION_COOKIE_SECURE = False
    REMEMBER_COOKIE_SECURE = False


from app import create_app  # noqa: E402
from app.extensions import db  # noqa: E402
from app.cli import ensure_reference_data  # noqa: E402
from app.models import Role, User, MemberProfile, PracticeRoom, RoomMember, Program, CourseModule, Lesson, LessonFile, CourseJoin, Event, EventRSVP, Batch, PartnerPair  # noqa: E402
from app.models.base import utcnow  # noqa: E402

app = create_app(C)
with app.app_context():
    db.drop_all()
    db.create_all()
    ensure_reference_data()
    us = []
    for e, n in (("a@t.dev", "Amal"), ("b@t.dev", "Basma"), ("c@t.dev", "Dana")):
        u = User(email=e, full_name=n, role=Role.query.filter_by(name="member").first())
        u.set_password("Password123")
        u.profile = MemberProfile(english_level="B1-B2", accepted_guidelines=True)
        db.session.add(u)
        us.append(u)
    db.session.flush()
    r = PracticeRoom(title="Call test", host_id=us[0].id, capacity=8, duration_minutes=30,      # 30: the host is offered "+5 min"
                     ends_at=utcnow() + timedelta(minutes=60))
    db.session.add(r)
    db.session.flush()
    for u in us:
        db.session.add(RoomMember(room_id=r.id, user_id=u.id, last_seen=utcnow()))
    # a 60-second test video as a lesson of a free course the host has started
    import imageio_ffmpeg
    from app.storage import get_storage
    from app.towers import save_open_towers
    shutil.rmtree(MEDIA, ignore_errors=True)
    os.makedirs(MEDIA)
    clip, key = os.path.join(MEDIA, "clip.webm"), "0" * 32 + ".webm"
    subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), "-loglevel", "error", "-y", "-f", "lavfi", "-i",
                    "testsrc2=size=320x180:rate=10:duration=60", "-f", "lavfi", "-i", "sine=frequency=300:duration=60",
                    "-c:v", "libvpx", "-g", "20", "-b:v", "150k", "-c:a", "libopus", clip], check=True)
    get_storage("local").put_file(clip, key, "video/webm")
    p = Program(slug="shadowing-check", name_en="Shadowing", name_ar="شادوينق", levels="A1-A2", tower=2, is_published=True)
    m = CourseModule(program=p, title_en="Week 1", title_ar="الأسبوع 1")
    ls = Lesson(module=m, title_en="Lesson 1: At the café", title_ar="الدرس 1: في المقهى")
    db.session.add_all([p, m, ls, LessonFile(lesson=ls, kind="video", status="ready", storage="local", key=key,
                                             mime="video/webm")])
    db.session.flush()
    db.session.add(CourseJoin(user_id=us[0].id, program_id=p.id))
    save_open_towers([1, 2])
    # an event held in that room, for the microphone help on its page (mic.js)
    ev = Event(title="Coffee chat", created_by_id=us[0].id, starts_at=utcnow(), duration_minutes=60, room_id=r.id)
    db.session.add(ev)
    db.session.flush()
    db.session.add(EventRSVP(event_id=ev.id, user_id=us[1].id))
    # a partner call of the first two, not started yet: room 2 (extend.js)
    r2 = PracticeRoom(title="Partner call", host_id=us[0].id, capacity=2, kind="pair")
    b = Batch(program_id=p.id, name="Check", start_date=utcnow().date(), end_date=utcnow().date() + timedelta(days=40))
    db.session.add_all([r2, b])
    db.session.flush()
    db.session.add(PartnerPair(lesson_id=ls.id, batch_id=b.id, user_ids=f"{us[0].id},{us[1].id}", room_id=r2.id))
    db.session.commit()
app.run(port=5055, threaded=True)
