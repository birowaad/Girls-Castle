import pytest

from app import create_app
from app.extensions import db
from app.cli import ensure_reference_data
from app.models import Role, User, MemberProfile, Program, Batch, Instructor, Session, DiscussionTopic, LearningResource
from app.models.base import utcnow
from config import TestConfig
from datetime import date, timedelta


@pytest.fixture(autouse=True)
def no_weekly_paid_times(monkeypatch):
    """The weekly paid-course times (Saturday 7:30 pm, Tuesday 6 pm Sudan) close rooms and events to ordinary members, so
    any test that starts "in 5 hours" or "now" would fail when it happens to run near them. Off by default in the tests;
    test_paid_sessions.py turns them back on."""
    monkeypatch.setattr("app.events.exclusive.DEFAULT_SLOTS", ())


@pytest.fixture
def app():
    app = create_app(TestConfig)
    with app.app_context():
        db.create_all()
        ensure_reference_data()
        yield app
        db.session.remove()
        db.drop_all()


def make(email, role, name="Test User"):
    u = User(email=email, full_name=name, role=Role.query.filter_by(name=role).first())
    u.set_password("Password123")
    u.profile = MemberProfile(english_level="B1-B2", accepted_guidelines=True)
    db.session.add(u)
    return u


@pytest.fixture
def data(app):
    admin = make("admin@t.dev", "super_admin", "Admin")
    trainer = make("trainer@t.dev", "trainer", "Trainer")
    other_trainer = make("trainer2@t.dev", "trainer", "Other")
    member = make("member@t.dev", "member", "Sara Member")
    member2 = make("member2@t.dev", "member", "Mona Member")
    ins = Instructor(display_name="Trainer", user=trainer)
    ins2 = Instructor(display_name="Other", user=other_trainer)
    p = Program(slug="speaking-course", name_en="Speaking Course", name_ar="دورة المحادثة", levels="B1-B2", summary_en="S", summary_ar="و")
    p2 = Program(slug="debate-club", name_en="Debate Club", name_ar="نادي المناظرة", levels="B2-C1")
    b = Batch(program=p, name="Batch 1", start_date=date.today(), end_date=date.today() + timedelta(days=30), instructor=ins, capacity=1, status="open")
    b2 = Batch(program=p2, name="Batch 1", start_date=date.today(), end_date=date.today() + timedelta(days=30), instructor=ins2, capacity=5, status="open")
    s = Session(batch=b, title="Intro", starts_at=utcnow() - timedelta(hours=1))
    topic = DiscussionTopic(category="lifestyle", title_en="Weekend", title_ar="العطلة")
    r_all = LearningResource(category="vocabulary", title_en="Public", title_ar="عام")
    r_p2 = LearningResource(category="grammar", title_en="Debate only", title_ar="للمناظرة", program=p2)
    db.session.add_all([ins, ins2, p, p2, b, b2, s, topic, r_all, r_p2])
    db.session.commit()
    return dict(admin=admin.id, trainer=trainer.id, member=member.id, member2=member2.id, batch=b.id, batch2=b2.id,
                session=s.id, topic=topic.id, program=p.id)


def login(client, email, password="Password123"):
    return client.post("/auth/login", data={"email": email, "password": password})


@pytest.fixture
def client(app):
    return app.test_client()
