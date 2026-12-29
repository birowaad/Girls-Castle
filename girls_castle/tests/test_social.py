"""Member inner app: profile pictures, friends, topic slides, calendar file, search."""
import io
from datetime import timedelta, date

from PIL import Image
from flask import g

from app.extensions import db
from app.models import User, Friendship, FeaturedTopic, UserAvatar, Event, EventRSVP, Notification
from app.models.base import utcnow
from tests.conftest import login


class Fresh:
    def __init__(self, c):
        self.c = c

    def __getattr__(self, name):
        fn = getattr(self.c, name)

        def call(*a, **kw):
            g.pop("_login_user", None)
            return fn(*a, **kw)
        return call


def _png(w=800, h=500):
    buf = io.BytesIO()
    Image.new("RGB", (w, h), (128, 0, 8)).save(buf, "PNG")
    buf.seek(0)
    return buf


def test_avatar_upload_preset_and_privacy(app, data):
    a = Fresh(app.test_client()); login(a, "member@t.dev")
    r = a.post("/auth/profile/avatar", data={"action": "upload", "photo": (_png(), "me.png")}, content_type="multipart/form-data")
    assert r.status_code == 302
    u = db.session.get(User, data["member"])
    assert u.profile.avatar.startswith("photo:")
    row = db.session.get(UserAvatar, u.id)
    img = Image.open(io.BytesIO(row.data))
    assert img.size == (256, 256) and img.format == "WEBP"
    assert a.get(f"/auth/avatar/{u.id}").status_code == 200
    anon = Fresh(app.test_client())
    assert anon.get(f"/auth/avatar/{u.id}").status_code == 302  # signed-in members only
    # not an image -> refused
    a.post("/auth/profile/avatar", data={"action": "upload", "photo": (io.BytesIO(b"hello"), "x.png")}, content_type="multipart/form-data")
    assert db.session.get(User, u.id).profile.avatar.startswith("photo:")
    a.post("/auth/profile/avatar", data={"action": "preset", "preset": 3})
    assert db.session.get(User, u.id).profile.avatar == "preset:3" and not db.session.get(UserAvatar, u.id)
    assert a.post("/auth/profile/avatar", data={"action": "preset", "preset": 99}).status_code == 400


def test_friend_request_flow(app, data):
    a, b = Fresh(app.test_client()), Fresh(app.test_client())
    login(a, "member@t.dev"); login(b, "member2@t.dev")
    assert "Mona Member" in a.get("/my-castle/members").get_data(as_text=True)
    a.post(f"/my-castle/members/{data['member2']}/friend", data={"action": "request"})
    f = Friendship.between(data["member"], data["member2"])
    assert f.status == "pending"
    assert Notification.query.filter_by(user_id=data["member2"], message_key="notif.friend_request").count() == 1
    page = b.get("/my-castle/members").get_data(as_text=True)
    assert 'id="requests"' in page
    b.post(f"/my-castle/members/{data['member']}/friend", data={"action": "accept"})
    assert Friendship.between(data["member"], data["member2"]).status == "accepted"
    assert data["member2"] in Friendship.friend_ids(data["member"])
    # a second request does not duplicate
    a.post(f"/my-castle/members/{data['member2']}/friend", data={"action": "request"})
    assert Friendship.query.count() == 1
    a.post(f"/my-castle/members/{data['member2']}/friend", data={"action": "remove"})
    assert Friendship.query.count() == 0
    assert a.post(f"/my-castle/members/{data['member']}/friend", data={"action": "request"}).status_code == 400  # not yourself


def test_telegram_only_for_friends(app, data):
    u2 = db.session.get(User, data["member2"]); u2.profile.telegram_username = "mona_tg"; db.session.commit()
    a = Fresh(app.test_client()); login(a, "member@t.dev")
    assert "mona_tg" not in a.get(f"/my-castle/members/{data['member2']}").get_data(as_text=True)
    db.session.add(Friendship(requester_id=data["member"], addressee_id=data["member2"], status="accepted")); db.session.commit()
    assert "mona_tg" in a.get(f"/my-castle/members/{data['member2']}").get_data(as_text=True)


def test_guest_cannot_browse_members(app, data):
    u = db.session.get(User, data["member"]); u.trial_ends_at = utcnow() - timedelta(days=1); db.session.commit()
    a = Fresh(app.test_client()); login(a, "member@t.dev")
    r = a.get("/my-castle/members")
    assert r.status_code == 302 and "/membership" in r.headers["Location"]
    assert "membership" in a.get("/search?q=Mona&in=members").get_data(as_text=True)


def test_trainer_manages_slides_members_see_them(app, data):
    t = Fresh(app.test_client()); login(t, "trainer@t.dev")
    t.post("/admin/featured", data={"title_en": "Book & Film Club", "title_ar": "نادي الكتب والأفلام", "eyebrow_en": "December topic",
                                    "link": "/events/", "art": "film", "is_active": "on", "starts_on": str(date.today() - timedelta(days=1))})
    assert FeaturedTopic.query.count() == 1
    bad = t.post("/admin/featured", data={"title_en": "x", "title_ar": "y", "link": "javascript:alert(1)", "is_active": "on"})
    assert FeaturedTopic.query.count() == 1 and bad.status_code == 302
    m = Fresh(app.test_client()); login(m, "member@t.dev")
    assert m.get("/admin/featured").status_code in (302, 403)
    m.get("/lang/en")
    home = m.get("/my-castle/").get_data(as_text=True)
    assert "Book &amp; Film Club" in home and 'class="app-side"' in home
    future = FeaturedTopic.query.first(); future.starts_on = date.today() + timedelta(days=5); db.session.commit()
    assert "Book &amp; Film Club" not in m.get("/my-castle/").get_data(as_text=True)


def test_next_event_card_and_calendar(app, data):
    starts = utcnow() + timedelta(hours=5)
    if starts.weekday() in (1, 5):      # Tuesday and Saturday evenings are only for paid-course students (events/exclusive.py)
        starts += timedelta(days=1)
    ev = Event(kind="official", title="Grammar Spot", starts_at=starts, created_by_id=data["admin"], is_public=True)
    db.session.add(ev); db.session.flush()
    db.session.add(EventRSVP(event_id=ev.id, user_id=data["member"])); db.session.commit()
    a = Fresh(app.test_client()); login(a, "member@t.dev")
    home = a.get("/my-castle/").get_data(as_text=True)
    assert "Grammar Spot" in home and "data-countdown" in home
    ics = a.get(f"/my-castle/events/{ev.id}.ics")
    assert ics.status_code == 200 and b"BEGIN:VEVENT" in ics.data and b"Grammar Spot" in ics.data


def test_search(app, data):
    a = Fresh(app.test_client()); login(a, "member@t.dev")
    assert "Mona Member" in a.get("/search?q=Mona&in=members").get_data(as_text=True)
    assert a.get("/search?q=plant&in=books").status_code == 200
