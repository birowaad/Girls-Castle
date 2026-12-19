"""Homepage 'Now in the castle' strip: counts only from 3 people, no member names, guests see public sessions only."""
from datetime import timedelta

from app.extensions import db
from app.models import User, Event, PracticeRoom
from app.models.practice import RoomMember
from app.models.base import utcnow


def _room(host, users):
    now = utcnow()
    r = PracticeRoom(title="Morning chat", host_id=host.id, capacity=8, duration_minutes=20, ends_at=now + timedelta(minutes=10))
    db.session.add(r); db.session.flush()
    for u in users:
        db.session.add(RoomMember(room_id=r.id, user_id=u.id, last_seen=now))
    db.session.commit()
    return r


def test_strip_hides_small_counts_and_names(app, client, data):
    users = User.query.all()
    member = User.query.filter_by(email="member@t.dev").first()
    _room(member, [member])                                   # only one person: no count shown
    db.session.add(Event(title="Public club", starts_at=utcnow() + timedelta(minutes=40), duration_minutes=30,
                         created_by_id=member.id, is_public=True))
    db.session.add(Event(title="Members only talk", starts_at=utcnow() + timedelta(minutes=50), duration_minutes=30,
                         created_by_id=member.id, is_public=False))
    db.session.commit()
    html = client.get("/").get_data(as_text=True)
    assert "data-castle-now" in html and "Public club" in html
    assert "Members only talk" not in html                    # guests: public sessions only
    assert "members talking now" not in html                  # 1 person is below the threshold
    assert "Next session" in html
    assert member.full_name not in html and member.first_name not in html.split("data-castle-now")[1].split("</section>")[0]
    assert "/auth/register?next=/events/" in html            # guests are sent to sign up, then to the session
    # three or more people: the counts appear
    _room(member, [u for u in users if u.id != member.id][:3])
    strip = client.get("/castle-now")
    assert strip.status_code == 200 and strip.headers["Cache-Control"] == "no-store"
    assert "2 rooms open · 4 members talking now" in strip.get_data(as_text=True)   # 1 + 3 people, 2 rooms


def test_register_returns_to_chosen_session(app, client):
    client.get("/auth/register?next=/events/7")
    with client.session_transaction() as s:
        assert s["after_signup"] == "/events/7"
    client.get("/auth/register?next=https://evil.example/x")   # never off-site
    with client.session_transaction() as s:
        assert s["after_signup"] == "/events/7"
