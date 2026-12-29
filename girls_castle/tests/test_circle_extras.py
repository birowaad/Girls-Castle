"""Pictures, voice notes, polls, mentions and the week's highlights in the course groups and the castle community."""
import io
import os
import wave

import pytest
from PIL import Image

from app.extensions import db
from app.models import CirclePost, CircleVote, Enrollment, Notification, Report
from tests.conftest import login

JSON = {"Accept": "application/json"}
URL = "/community/"


@pytest.fixture(autouse=True)
def uploads(app, tmp_path):
    app.config["UPLOAD_FOLDER"] = str(tmp_path)
    return tmp_path / "course"


def _as(client, who):
    client.post("/auth/logout")
    login(client, f"{who}@t.dev")


def _seat(data, who):
    db.session.add(Enrollment(user_id=data[who], batch_id=data["batch"], status="active"))
    db.session.commit()


def _picture(size=(2400, 1200)):
    img, out = Image.new("RGB", size, "#800008"), io.BytesIO()
    exif = Image.Exif()
    exif[0x010F] = "SecretPhone"
    img.save(out, "JPEG", exif=exif)
    return io.BytesIO(out.getvalue()), "photo.jpg"


def _sound(seconds=2):
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(8000)
        w.writeframes(b"\0\1" * 8000 * seconds)
    return io.BytesIO(out.getvalue()), "voice.wav"


def _send(client, url=URL, **form):
    return client.post(url, data=form, headers=JSON, content_type="multipart/form-data")


def _notes(uid, key):
    return Notification.query.filter_by(user_id=uid, message_key=key).count()


def _file(post, what):
    return f"/courses/circle/message/{post.id}/{what}"


def test_picture_is_small_clean_and_goes_with_the_post(app, client, data, uploads):
    _as(client, "member")
    for _ in range(2):                                  # sent again after a cut connection: one post, one file
        assert _send(client, photo=_picture(), nonce="a" * 32).json["ok"]
    post = CirclePost.query.one()
    assert (post.body, post.image_w, post.image_h) == ("", 1080, 540) and len(os.listdir(uploads)) == 1
    r = client.get(_file(post, "photo"))
    assert r.mimetype == "image/webp" and b"SecretPhone" not in r.data and "private" in r.headers["Cache-Control"]
    r.close()
    assert _file(post, "photo") in client.get(URL).text
    assert client.get(_file(post, "voice")).status_code == 404
    for bad in ((io.BytesIO(b"not a picture"), "x.jpg"), (io.BytesIO(b"<svg/>"), "x.svg")):
        assert _send(client, photo=bad).status_code == 400
    client.post("/auth/logout")
    assert client.get(_file(post, "photo")).status_code == 302
    _as(client, "member")
    client.post(f"/courses/circle/message/{post.id}/delete")
    assert os.listdir(uploads) == []


def test_voice_note_and_group_privacy(app, client, data, uploads):
    _seat(data, "member")
    group = f"/courses/circle/{data['batch']}"
    _as(client, "member")
    assert _send(client, group, voice=_sound()).json["ok"]
    post = CirclePost.query.one()
    assert post.audio_seconds == 2 and post.audio_key.endswith(".m4a")
    r = client.get(_file(post, "voice"))
    assert r.status_code == 200 and r.mimetype == "audio/mp4"
    r.close()
    assert _send(client, group, voice=_sound(130)).status_code == 400
    assert _send(client, group, voice=(io.BytesIO(b"noise" * 200), "voice.webm")).status_code == 400
    assert _send(client, group, body="In a reply", voice=_sound(), parent=post.id).json["ok"]
    _as(client, "member2")                              # not in this group
    assert client.get(_file(post, "voice")).status_code == 403
    _as(client, "trainer")
    html = client.get(group).text
    assert 'data-seconds="2"' in html
    db.session.add(Report(reporter_id=data["trainer"], circle_post_id=post.id, reason="x"))
    db.session.commit()
    _as(client, "admin")
    assert _file(post, "voice") in client.get("/admin/community").text
    post.is_hidden = True
    db.session.commit()
    assert client.get(_file(post, "voice")).status_code == 404
    post.is_hidden = False
    db.session.commit()
    client.post(f"/courses/circle/message/{post.id}/delete")
    assert os.listdir(uploads) == []                    # the reply's sound too


def test_poll_one_secret_vote(app, client, data):
    _as(client, "member")
    assert _send(client, body="Which day?", option=["Sunday", " ", "", ""]).status_code == 400
    assert _send(client, body="", option=["Sunday", "Monday"]).status_code == 400
    assert _send(client, body="Which day?", option=["Sunday", "Monday", "Sunday", ""]).json["ok"]
    assert _send(client, body="Another?", option=["A", "B"]).json["ok"]
    poll, other = CirclePost.query.order_by(CirclePost.id)
    assert [o.text for o in poll.options] == ["Sunday", "Monday"]
    url, (sun, mon) = f"/courses/circle/message/{poll.id}/vote", [o.id for o in poll.options]
    _as(client, "member2")
    assert "%</b>" not in client.get(URL).text                  # the result waits for her own vote
    assert "0%</b>" in client.post(url, data={"option": sun}, headers=JSON).json["html"]
    html = client.post(url, data={"option": mon}, headers=JSON).json["html"]
    assert "100%</b>" in html and CircleVote.query.count() == 1
    assert client.post(url, data={"option": other.options[0].id}, headers=JSON).status_code == 400
    assert client.post(url, data={"option": mon}).status_code == 302
    client.post("/auth/logout")
    login(client, "member@t.dev")
    client.post(f"/courses/circle/message/{poll.id}/delete")
    assert CircleVote.query.count() == 0


def test_mentions(app, client, data):
    _as(client, "member2")
    assert "circle-names" not in client.get(URL).text           # nobody has written: no names given away
    _send(client, body="Hello all")
    _as(client, "member")
    page = client.get(URL).text
    assert '["Mona Member"]' in page and "Other" not in page
    _send(client, body="Hi @Mona Member <b> https://example.com/@Mona @Trainer")
    post = CirclePost.query.filter(CirclePost.body.startswith("Hi")).one()
    assert [m.user_id for m in post.mentions] == [data["member2"]]
    assert _notes(data["member2"], "notif.hall_mention") == 1 and _notes(data["trainer"], "notif.hall_mention") == 0
    _as(client, "member2")
    html = client.get(URL).text
    assert '<b class="circle-at is-me"><bdi>@Mona Member</bdi></b> &lt;b&gt; <a href="https://example.com/@Mona"' in html
    first = CirclePost.query.filter_by(body="Hello all").one()
    _as(client, "member")
    _send(client, body="@Mona Member yes", parent=first.id)     # a reply that names her: one notification, not two
    assert _notes(data["member2"], "notif.hall_mention") == 1 and _notes(data["member2"], "notif.hall_reply") == 1


def test_group_mentions_reach_the_trainer_once(app, client, data):
    _seat(data, "member")
    group = f"/courses/circle/{data['batch']}"
    _as(client, "member")
    assert '["Trainer"]' in client.get(group).text              # she can call her trainer before anyone writes
    _send(client, group, body="@Trainer a question")
    assert _notes(data["trainer"], "notif.circle_mention") == 1 and _notes(data["trainer"], "notif.circle_new") == 0


def test_highlights_of_the_week(app, client, data):
    _as(client, "member")
    for body in ("quiet one", "loved one"):
        _send(client, body=body)
    loved = CirclePost.query.filter_by(body="loved one").one()
    _send(client, body="my own reply", parent=loved.id)
    assert "circle-top-h" not in client.get(URL).text           # her own replies do not count
    _as(client, "member2")
    _send(client, body="great", parent=loved.id)
    html = client.get(URL).text
    top = html[html.index('id="circle-top-h"'):html.index("hall-filter")]
    assert "loved one" in top and "quiet one" not in top
    assert "circle-top-h" not in client.get(URL + "?show=talk").text


def test_many_replies_fold(app, client, data):
    _as(client, "member")
    _send(client, body="top")
    top = CirclePost.query.one()
    for n in range(5):
        _send(client, body=f"r{n}.", parent=top.id)
    html = client.get(URL).text
    fold = html[html.index('class="circle-old"'):]
    fold = fold[:fold.index('id="m5"')]
    assert "Show earlier replies (3)" in fold and all(f"r{n}." in fold for n in range(3)) and "r3." not in fold
