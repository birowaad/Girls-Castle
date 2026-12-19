"""Local server for the two-browser voice-call check (tools/voice_check/call.js). Creates a throwaway SQLite DB with
two members in one open practice room and serves on 127.0.0.1:5055. Never point it at the live database."""
import os
import sys
import tempfile
from datetime import timedelta

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, ROOT)
DB = os.path.join(tempfile.gettempdir(), "gc_voice_check.db")
os.environ["DATABASE_URL"] = "sqlite:///" + DB

from config import Config  # noqa: E402


class C(Config):
    WTF_CSRF_ENABLED = False
    RATELIMIT_ENABLED = False
    HUMAN_CHECK = False
    SECRET_KEY = "voice-check"
    SQLALCHEMY_DATABASE_URI = "sqlite:///" + DB
    SESSION_COOKIE_SECURE = False
    REMEMBER_COOKIE_SECURE = False


from app import create_app  # noqa: E402
from app.extensions import db  # noqa: E402
from app.cli import ensure_reference_data  # noqa: E402
from app.models import Role, User, MemberProfile, PracticeRoom, RoomMember  # noqa: E402
from app.models.base import utcnow  # noqa: E402

app = create_app(C)
with app.app_context():
    db.drop_all()
    db.create_all()
    ensure_reference_data()
    us = []
    for e, n in (("a@t.dev", "Amal"), ("b@t.dev", "Basma")):
        u = User(email=e, full_name=n, role=Role.query.filter_by(name="member").first())
        u.set_password("Password123")
        u.profile = MemberProfile(english_level="B1-B2", accepted_guidelines=True)
        db.session.add(u)
        us.append(u)
    db.session.flush()
    r = PracticeRoom(title="Call test", host_id=us[0].id, capacity=8, duration_minutes=60,
                     ends_at=utcnow() + timedelta(minutes=60))
    db.session.add(r)
    db.session.flush()
    for u in us:
        db.session.add(RoomMember(room_id=r.id, user_id=u.id, last_seen=utcnow()))
    db.session.commit()
app.run(port=5055, threaded=True)
