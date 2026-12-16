"""Accessibility mode, PDF text versions, voice-room time, badges with progress, member titles and the companion."""
import json
from datetime import timedelta
from unittest import mock

from app.extensions import db
from app.journey import rank_for, points, practice_time, RANKS
from app.models import User, VoiceSession, MemberAchievement, Notification, LessonFile, Post, DiscussionTopic
from app.models.base import utcnow
from tests.conftest import login
from tests.test_voice import Fresh, _room
from tests.test_course_media import media_app, _lesson, _upload  # noqa: F401  (fixture)


def _codes(uid):
    return {ma.achievement.code for ma in MemberAchievement.query.filter_by(user_id=uid)}


# ---------------------------------------------------------------- voice-room time
def test_voice_time_counts_only_with_others_and_short_gaps(app, data):
    room = _room(data)
    a, b = Fresh(app.test_client()), Fresh(app.test_client())
    login(a, "member@t.dev"); login(b, "member2@t.dev")
    ja = a.post(f"/practice/room/{room.id}/voice/join").get_json()
    row = VoiceSession.query.filter_by(user_id=data["member"], sid=ja["sid"]).one()
    # alone in the call: nothing counts
    row.last_beat = utcnow() - timedelta(seconds=10); db.session.commit()
    a.get(f"/practice/room/{room.id}/voice/poll?sid={ja['sid']}")
    assert db.session.get(VoiceSession, row.id).seconds == 0
    # with a second member: the 10 seconds since the last heartbeat count
    b.post(f"/practice/room/{room.id}/voice/join")
    row = db.session.get(VoiceSession, row.id); row.last_beat = utcnow() - timedelta(seconds=10); db.session.commit()
    talk = a.get(f"/practice/room/{room.id}/voice/poll?sid={ja['sid']}").get_json()["talk_seconds"]
    assert 9 <= db.session.get(VoiceSession, row.id).seconds <= 11 and talk == db.session.get(VoiceSession, row.id).seconds
    # a long silence (closed or sleeping tab) does not count
    row = db.session.get(VoiceSession, row.id); before = row.seconds
    row.last_beat = utcnow() - timedelta(minutes=10); db.session.commit()
    a.get(f"/practice/room/{room.id}/voice/poll?sid={ja['sid']}")
    assert db.session.get(VoiceSession, row.id).seconds == before


def test_long_muted_idle_tab_stops_counting(app, data):
    room = _room(data)
    a, b = Fresh(app.test_client()), Fresh(app.test_client())
    login(a, "member@t.dev"); login(b, "member2@t.dev")
    ja = a.post(f"/practice/room/{room.id}/voice/join").get_json()
    b.post(f"/practice/room/{room.id}/voice/join")
    row = VoiceSession.query.filter_by(sid=ja["sid"]).one()
    row.muted_since = utcnow() - timedelta(minutes=40); row.last_beat = utcnow() - timedelta(seconds=10); db.session.commit()
    a.get(f"/practice/room/{room.id}/voice/poll?sid={ja['sid']}&muted=1")
    assert db.session.get(VoiceSession, row.id).seconds == 0
    # unmuting counts again
    row = db.session.get(VoiceSession, row.id); row.last_beat = utcnow() - timedelta(seconds=10); db.session.commit()
    a.get(f"/practice/room/{room.id}/voice/poll?sid={ja['sid']}&muted=0")
    assert db.session.get(VoiceSession, row.id).seconds >= 9


# ---------------------------------------------------------------- time, badges, titles
def _voice(uid, minutes, days_ago=0):
    t = utcnow() - timedelta(days=days_ago)
    db.session.add(VoiceSession(user_id=uid, sid="s%d%d" % (uid, minutes), started_at=t, last_beat=t, seconds=minutes * 60))
    db.session.commit()


def test_practice_time_week_month_total_and_goal(app, data):
    u = db.session.get(User, data["member"])
    _voice(u.id, 40)
    _voice(u.id, 30, days_ago=40)
    tm = practice_time(u)
    assert tm["week"] == 40 and tm["total"] == 70 and tm["voice"] == 70
    assert tm["goal"] == 60 and tm["goal_left"] == 20 and tm["goal_pct"] == 67


def test_time_badges_progress_and_dashboard(app, client, data):
    _voice(data["member"], 61)
    login(client, "member@t.dev")
    html = client.get("/my-castle/?lang=en").get_data(as_text=True)
    assert "speaking_hour_1" in _codes(data["member"])
    assert "My practice time" in html and "role=\"progressbar\"" in html
    page = client.get(f"/my-castle/members/{data['member']}/achievements?b=speaking_hours_10").get_data(as_text=True)
    assert "How to earn it" in page and "aria-valuenow=\"10\"" in page   # 61 of 600 minutes


def test_ranks_rise_never_fall_and_notify(app, client, data):
    u = db.session.get(User, data["member"])
    u.created_at = utcnow() - timedelta(days=30); db.session.commit()
    login(client, "member@t.dev")
    client.get("/my-castle/")
    assert db.session.get(User, u.id).profile.rank == "newcomer"          # 4 weeks of membership = 4 points
    _voice(u.id, 600)                                                      # + 60 points of practice
    client.get("/my-castle/")
    assert db.session.get(User, u.id).profile.rank == "voice"
    assert Notification.query.filter_by(user_id=u.id, message_key="notif.rank_up").count() == 1
    VoiceSession.query.delete(); db.session.commit()
    client.get("/my-castle/")
    assert db.session.get(User, u.id).profile.rank == "voice"              # titles never go down


def test_rank_rules():
    base = {"attended": 0, "minutes": 0, "posts": 0, "comments": 0, "activities": 0, "days": 0}
    assert rank_for(base)["code"] == "newcomer"
    assert rank_for({**base, "attended": 100, "days": 3})["code"] == "newcomer"   # needs time in the castle too
    assert rank_for({**base, "attended": 200, "days": 400})["code"] == "queen"
    assert points({**base, "minutes": 95, "posts": 2}) == 9 + 4
    assert [r[0] for r in RANKS] == ["newcomer", "resident", "voice", "knight", "princess", "queen"]


def test_founder_title_and_privacy(app, client, data):
    u = db.session.get(User, data["member"]); u.founding_at = utcnow(); db.session.commit()
    _voice(u.id, 45)
    topic = db.session.get(DiscussionTopic, data["topic"])
    db.session.add(Post(topic_id=topic.id, author_id=u.id, body="Hello everyone")); db.session.commit()
    login(client, "member2@t.dev")
    prof = client.get(f"/my-castle/members/{u.id}?lang=ar").get_data(as_text=True)
    assert "m-founder" in prof and "Founder" in prof and "Newcomer" in prof
    assert "<dl class=\"journey-times\">" not in prof and "<div class=\"pf-time\">" not in prof   # others never see her time
    assert "m-founder" in client.get("/my-castle/members").get_data(as_text=True)
    assert "m-founder" in client.get(f"/community/topic/{topic.id}").get_data(as_text=True)
    client.post("/auth/logout")
    login(client, "member@t.dev")
    mine = client.get(f"/my-castle/members/{u.id}?lang=en").get_data(as_text=True)
    assert "<dl class=\"journey-times\">" in mine and "45 min" in mine


# ---------------------------------------------------------------- accessibility mode
def test_a11y_toggle_for_guests_and_members(app, client, data):
    assert 'class="a11y"' not in client.get("/").get_data(as_text=True)
    client.post("/a11y", data={"on": "1"})
    assert 'class="a11y"' in client.get("/").get_data(as_text=True)
    assert 'aria-pressed="true"' in client.get("/auth/register").get_data(as_text=True)
    login(client, "member@t.dev")
    client.post("/a11y", data={"on": "1"})
    assert db.session.get(User, data["member"]).profile.a11y_mode is True
    client.post("/a11y", data={"on": "0"})
    assert db.session.get(User, data["member"]).profile.a11y_mode is False


def test_page_landmarks_and_bell_name(app, client, data):
    html = client.get("/").get_data(as_text=True)
    assert 'role="contentinfo"' not in html and 'id="gc-live"' in html and "female-voice.js" in html
    login(client, "member@t.dev")
    page = client.get("/my-castle/").get_data(as_text=True)
    assert 'class="app-bell" aria-label' not in page


def _text_pdf(lines):
    """A tiny real PDF with a text layer (Helvetica)."""
    content = "BT /F1 18 Tf 40 760 Td " + " ".join(f"({ln}) Tj 0 -24 Td" for ln in lines) + " ET"
    objs = ["<< /Type /Catalog /Pages 2 0 R >>", "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
            f"<< /Length {len(content)} >>\nstream\n{content}\nendstream",
            "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    out, offs = "%PDF-1.4\n", []
    for i, o in enumerate(objs, start=1):
        offs.append(len(out)); out += f"{i} 0 obj\n{o}\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n" + "".join(f"{o:010d} 00000 n \n" for o in offs)
    out += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n"
    return out.encode("latin-1")


def test_pdf_text_is_extracted_editable_and_shown(media_app, client, data):  # noqa: F811
    lid = _lesson(data)
    login(client, "trainer@t.dev")
    f = _upload(client, lid, "Unit 1.pdf", _text_pdf(["Present simple", "I work every day"]))
    lf = db.session.get(LessonFile, f["id"])
    assert lf.status == "ready" and "Present simple" in (lf.text or "")
    client.post(f"/admin/lesson-files/{lf.id}/text", data={"text": "Corrected text version"})
    assert db.session.get(LessonFile, lf.id).text == "Corrected text version"
    client.post("/auth/logout")
    login(client, "member@t.dev")
    html = client.get(f"/courses/lesson/{lid}").get_data(as_text=True)
    assert "Corrected text version" in html and "data-read-aloud" in html


# ---------------------------------------------------------------- companion
def test_companion_faq_without_key(app, client, data):
    app.config["ANTHROPIC_API_KEY"] = None
    d = client.post("/companion/ask", json={"text": "كيف أختبر مستواي؟"}).get_json()
    assert d["ai"] is False and "الميكروفون" in d["reply"] and d["links"][0]["url"] == "/placement/"
    d = client.post("/companion/ask", json={"text": "How do I join a session?"}).get_json()
    assert "RSVP" in d["reply"] and d["links"][0]["url"] == "/events/"
    assert client.post("/companion/ask", json={"text": ""}).status_code == 400


def test_companion_ai_reply_links_are_filtered(app, client, data):
    app.config["ANTHROPIC_API_KEY"] = "test-key"
    login(client, "member@t.dev")
    fake = mock.MagicMock()
    fake.__enter__.return_value.read.return_value = json.dumps({"content": [
        {"type": "thinking", "thinking": ""},
        {"type": "text", "text": '{"reply": "افتحي صفحة الفعاليات واضغطي سأحضر.", "links": ["/events/", "https://evil.example"]}'}]}).encode()
    with mock.patch("urllib.request.urlopen", return_value=fake) as call:
        d = client.post("/companion/ask", json={"text": "كيف أنضم؟", "history": [{"role": "companion", "text": "أهلًا"}],
                                                "page": "/my-castle/"}).get_json()
    assert d["ai"] and "الفعاليات" in d["reply"] and [l["url"] for l in d["links"]] == ["/events/"]
    sent = json.loads(call.call_args[0][0].data)
    assert "Dalila" in sent["system"] and sent["messages"][0]["role"] == "user" and sent["output_config"]["effort"] == "low"


def test_companion_page_and_form_work_without_js(app, client, data):
    app.config["ANTHROPIC_API_KEY"] = None
    client.get("/lang/ar")
    html = client.get("/companion/").get_data(as_text=True)
    assert "دليلة" in html and "cmp-launch" not in html
    r = client.post("/companion/ask", data={"text": "where are the courses"})
    assert r.status_code == 200 and "/programs/" in r.get_data(as_text=True)
    assert "cmp-launch" in client.get("/").get_data(as_text=True)


def test_complete_profile_badge_and_distinguished_look(app, client, data):
    from app.models import PlacementAttempt
    login(client, "member@t.dev")
    html = client.get(f"/my-castle/members/{data['member']}?lang=en").get_data(as_text=True)
    assert "pf-missing" in html and "pf-distinguished" not in html
    u = db.session.get(User, data["member"])
    u.profile.avatar, u.profile.telegram_username = "preset:1", "sara_c"
    db.session.add(PlacementAttempt(user_id=u.id, suggested_level="B1-B2", details="{}", audio_files=""))
    db.session.commit()
    client.post("/auth/profile", data={"full_name": "Sara Member", "country": "sudan", "preferred_language": "en",
                                       "occupation": "Nurse", "city": "Khartoum", "bio": "I love reading.",
                                       "goals": ["career"], "telegram_username": "sara_c", "weekly_goal_minutes": 60})
    assert "complete_profile" in _codes(u.id)
    client.post("/auth/logout")
    login(client, "member2@t.dev")
    other = client.get(f"/my-castle/members/{u.id}").get_data(as_text=True)
    assert "pf-distinguished" in other and "pf-missing" not in other
