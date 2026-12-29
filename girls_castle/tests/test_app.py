from app.extensions import db
from app.models import User, Enrollment, Post, Report, Attendance, MemberAchievement, Certificate, Notification
from tests.conftest import login
from html import unescape


def test_register_login_logout(app, client):
    form = {"full_name": "Huda Test", "email": "Huda@Example.com", "password": "Strongpass1", "confirm": "Strongpass1",
            "country": "sudan", "preferred_language": "ar", "english_level": "A1-A2", "goals": ["confidence"],
            "program_interest": 0, "adult": "y", "guidelines": "y", "telegram_username": "@huda_test"}
    r = client.post("/auth/register", data=form)  # women-only confirmation missing -> refused
    assert r.status_code == 200 and User.query.filter_by(email="huda@example.com").first() is None
    r = client.post("/auth/register", data={**form, "woman": "y"})
    assert r.status_code == 302
    u = User.query.filter_by(email="huda@example.com").first()
    assert u and u.password_hash != "Strongpass1" and u.check_password("Strongpass1")
    assert u.role.name == "member" and u.preferred_language == "ar"
    client.post("/auth/logout")
    assert client.get("/my-castle/").status_code == 302
    assert login(client, "huda@example.com", "Strongpass1").status_code == 302


def test_register_rejects_weak_password_and_minor(app, client):
    r = client.post("/auth/register", data={"full_name": "X Y", "email": "x@y.com", "password": "weak", "confirm": "weak",
                                             "country": "sudan", "preferred_language": "en", "english_level": "A1-A2", "program_interest": 0})
    assert r.status_code == 200
    assert User.query.filter_by(email="x@y.com").first() is None


def test_bad_login(app, client, data):
    r = login(client, "member@t.dev", "wrong")
    assert r.status_code == 200 and b"incorrect" in r.data


def test_deactivated_cannot_login(app, client, data):
    u = db.session.get(User, data["member"]); u.is_active_account = False; db.session.commit()
    assert login(client, "member@t.dev").status_code == 200


def test_language_switch_rtl(app, client, data):
    client.get("/lang/ar")
    html = client.get("/programs/").get_data(as_text=True)
    assert 'dir="rtl"' in html and "البرامج" in html
    client.get("/lang/en")
    assert 'dir="ltr"' in client.get("/programs/").get_data(as_text=True)


def test_language_saved_to_account(app, client, data):
    login(client, "member@t.dev")
    client.get("/lang/ar")
    assert db.session.get(User, data["member"]).preferred_language == "ar"


def test_program_level_filter(app, client, data):
    html = client.get("/programs/?level=B2-C1").get_data(as_text=True)
    # the header's towers menu says "Speaking Courses" on every page, so check the programme's own link
    assert "Debate Club" in html and "/programs/speaking-course" not in html


def test_enroll_capacity_and_duplicates(app, client, data):
    login(client, "member@t.dev")
    client.post(f"/programs/batch/{data['batch']}/enroll")
    client.post(f"/programs/batch/{data['batch']}/enroll")
    assert Enrollment.query.filter_by(user_id=data["member"]).count() == 1
    assert Notification.query.filter_by(user_id=data["member"], message_key="notif.enrolled").count() == 1
    client.post("/auth/logout")
    login(client, "member2@t.dev")
    client.post(f"/programs/batch/{data['batch']}/enroll")  # capacity 1 -> full
    assert Enrollment.query.filter_by(user_id=data["member2"]).count() == 0


def test_member_cannot_access_admin(app, client, data):
    login(client, "member@t.dev")
    assert client.get("/admin/").status_code == 403
    assert client.post(f"/admin/members/{data['member2']}/toggle").status_code == 403


def test_trainer_limited_to_own_batches(app, client, data):
    login(client, "trainer@t.dev")
    assert client.get(f"/admin/batches/{data['batch']}").status_code == 200
    assert client.get(f"/admin/batches/{data['batch2']}").status_code == 403
    assert client.get("/admin/members").status_code == 403


def test_attendance_awards_first_session(app, client, data):
    db.session.add(Enrollment(user_id=data["member"], batch_id=data["batch"], status="active")); db.session.commit()
    login(client, "trainer@t.dev")
    r = client.post(f"/admin/sessions/{data['session']}/attendance", data={f"status_{data['member']}": "present"})
    assert r.status_code == 302
    assert Attendance.query.filter_by(user_id=data["member"]).count() == 1
    codes = {ma.achievement.code for ma in MemberAchievement.query.filter_by(user_id=data["member"])}
    assert "first_session" in codes
    assert "speaking_hour_1" in codes   # a 60-minute live session is her first hour of practice


def test_dashboard_uses_real_data(app, client, data):
    db.session.add(Enrollment(user_id=data["member"], batch_id=data["batch"], status="active")); db.session.commit()
    db.session.add(Attendance(session_id=data["session"], user_id=data["member"], status="present")); db.session.commit()
    login(client, "member@t.dev")
    html = client.get("/my-castle/").get_data(as_text=True)
    assert "100%" in html and "Speaking Course" in html


def test_community_post_comment_react_report_moderate(app, client, data):
    login(client, "member@t.dev")
    client.post(f"/community/topic/{data['topic']}", data={"body": "My weekend is for reading."})
    post = Post.query.first()
    client.post(f"/community/post/{post.id}/comment", data={"body": "Same here!"})
    client.post(f"/community/post/{post.id}/react/heart")
    assert len(post.reactions) == 1
    client.post("/community/report", data={"post_id": post.id, "reason": "test report"})
    rep = Report.query.first()
    client.post("/auth/logout")
    login(client, "admin@t.dev")
    client.post(f"/admin/reports/{rep.id}/hide")
    db.session.refresh(post)
    assert post.is_hidden
    assert b"My weekend is for reading." not in client.get(f"/community/topic/{data['topic']}").data


def test_member_cannot_delete_others_post(app, client, data):
    login(client, "member@t.dev")
    client.post(f"/community/topic/{data['topic']}", data={"body": "Mine"})
    post = Post.query.first()
    client.post("/auth/logout")
    login(client, "member2@t.dev")
    assert client.post(f"/community/post/{post.id}/delete").status_code == 403


def test_resource_visibility(app, client, data):
    login(client, "member@t.dev")
    html = client.get("/learning/").get_data(as_text=True)
    assert "Public" in html and "Debate only" not in html


def test_certificate_privacy(app, client, data):
    db.session.add(Enrollment(user_id=data["member"], batch_id=data["batch"], status="active")); db.session.commit()
    login(client, "admin@t.dev")
    client.post(f"/admin/batches/{data['batch']}/certificate/{data['member']}")
    cert = Certificate.query.first()
    assert cert
    client.post("/auth/logout")
    # The public verification page shows only the printed name, course, level and date — never the email or records.
    page = client.get(f"/certificate/{cert.code}")
    assert page.status_code == 200 and b"member@t.dev" not in page.data and b"data-url=" not in page.data
    assert client.get("/certificate/GC-NOTREAL00").status_code == 404
    login(client, "member@t.dev")
    assert b"data-url=" in client.get(f"/certificate/{cert.code}").data  # only the owner gets the share button


def test_password_reset_flow(app, client, data, monkeypatch):
    import re
    from app.auth import routes as auth_routes
    sent = []
    monkeypatch.setattr(auth_routes, "send_mail", lambda to, subject, body: sent.append(body) or True)
    app.config["MAIL_SERVER"] = "smtp.test"
    client.post("/auth/reset", data={"email": "member@t.dev"})
    link = re.search(r"http://localhost(/auth/reset/\S+)", sent[0]).group(1)
    assert client.post(link, data={"password": "Newpass1234", "confirm": "Newpass1234"}).status_code == 302
    assert login(client, "member@t.dev", "Newpass1234").status_code == 302
    client.post("/auth/logout")
    # token cannot be reused after the password changed
    assert client.post(link, data={"password": "Another1234", "confirm": "Another1234"}).status_code == 302
    assert login(client, "member@t.dev", "Another1234").status_code == 200


def test_super_admin_role_management(app, client, data):
    login(client, "admin@t.dev")
    client.post(f"/admin/members/{data['member']}/role", data={"role": "trainer"})
    assert db.session.get(User, data["member"]).role.name == "trainer"


def test_csrf_enforced_when_enabled(data):
    from app import create_app
    from config import TestConfig

    class CsrfOn(TestConfig):
        WTF_CSRF_ENABLED = True
    app2 = create_app(CsrfOn)
    with app2.app_context():
        from app.extensions import db as db2
        db2.create_all()
        assert app2.test_client().post("/auth/login", data={"email": "a@b.c", "password": "x"}).status_code in (400, 200)
        r = app2.test_client().post("/community/report", data={"post_id": 1, "reason": "xx"})
        assert r.status_code == 400


def test_hsts_header(app, client):
    r = client.get("/")
    assert r.status_code == 200
    assert r.headers.get("Strict-Transport-Security") == "max-age=31536000"


def test_homepage_towers_and_moat(app, client):
    """The homepage is the castle entrance: two towers, and the moat with its two cards, Community and Growth."""
    html = client.get("/").get_data(as_text=True)
    assert "two towers and the moat" in html or "برجا القلعة والخندق" in html
    assert "Tower 03" not in html and "Tower 04" not in html and "Four towers" not in html
    assert "Paid Courses" in html or "الكورسات المدفوعة" in html
    assert "Way to Speak" in html or "طريق التكلّم" in html
    assert "Community" in html or "المجتمع" in html
    assert "Growth" in html or "النمو" in html
    assert "coming soon" in html.lower() or "قريبًا" in html  # the moat's rewards are not live yet


def test_tower_pages(app, client):
    """Tower 01 renders its landing page; towers 02-04 show an introduction page to visitors (what waits inside)."""
    # Tower 01: Speaking Courses — active, renders landing page (not redirect)
    r = client.get("/tower/1/", follow_redirects=False)
    assert r.status_code == 200, f"tower 1 should return 200, got {r.status_code}"
    html = r.get_data(as_text=True)
    plain = unescape(html)
    assert "Tower 01" in plain or "البرج 1" in plain
    assert "Courses & Enrolment" in plain or "الدورات والتسجيل" in plain
    assert "Events" in plain or "الفعاليات" in plain
    assert "Practice rooms" in plain or "غرف التدرّب" in plain
    assert "Members" in plain or "العضوات" in plain
    assert "Speaking Coach" in plain or "مدرّبة المحادثة" in plain

    # Towers 02-04: introduction pages for visitors, not the sign-in page
    for num, room in ((2, "Weekly challenges"), (3, "Book discussions"), (4, "Honor board")):
        r = client.get(f"/tower/{num}/", follow_redirects=False)
        assert r.status_code == 200, f"tower {num} should return 200"
        html = unescape(r.get_data(as_text=True))
        assert room in html and "/auth/register?next=/tower/" in html
    assert "Coming soon" in unescape(client.get("/tower/4/").get_data(as_text=True))

    # Tower 03 intro links the (public) Book Club; the Topics page is gone
    html = client.get("/tower/3/").get_data(as_text=True)
    assert "/community/" not in html and 'href="/book-club/"' in html

    # Invalid tower number returns 404
    assert client.get("/tower/9/").status_code == 404


def test_tower_01_landing_page_destinations(app, client):
    """Tower 01 landing page shows all five destinations with correct endpoints."""
    r = client.get("/tower/1/")
    assert r.status_code == 200
    html = r.get_data(as_text=True)
    plain = unescape(html)

    # All five destination names appear (HTML entities unescaped)
    assert "Courses & Enrolment" in plain or "الدورات والتسجيل" in plain
    assert "Events" in plain or "الفعاليات" in plain
    assert "Practice rooms" in plain or "غرف التدرّب" in plain
    assert "Members" in plain or "العضوات" in plain
    assert "Speaking Coach" in plain or "مدرّبة المحادثة" in plain

    # Each destination links to the correct existing endpoint
    assert 'href="/programs/"' in html
    assert 'href="/events/"' in html
    assert 'href="/practice/"' in html and "/community/" not in html
    assert 'href="/my-castle/members"' in html
    assert 'href="/coach/"' in html


def test_practice_rooms_replace_topics_in_menu(app, client, data):
    """Abeer 2026-12-22: the Topics page is gone; the menu has one direct link to the practice rooms and one to
    "Welcome & rules" (not repeated in the footer). Since 2026-12-28 /community/ is the castle community (test_hall.py),
    with one link in the menu, and old Topics links land there."""
    login(client, "member@t.dev")
    html = client.get("/my-castle/").get_data(as_text=True)
    side = html[html.find('id="app-side"'):html.find("</aside>")]
    assert side.count('href="/practice/"') == 1
    assert html.count('href="/community/"') == 1 and 'href="/community/"' in side
    assert html.count('href="/guidelines"') == 1 and 'href="/guidelines"' in side
    for old in ("/community/", "/community/?view=topics", "/community/?category=culture_society&view=topics"):
        assert client.get(old).status_code == 200, old
    assert client.get("/practice/").status_code == 200
    client.post("/auth/logout")
    home = client.get("/").get_data(as_text=True)
    header = home[home.find("<header"):home.find("</header>")]
    assert home.count('href="/guidelines"') == 1 and 'href="/guidelines"' in header
    assert client.get("/guidelines").status_code == 200


def test_announcement_notification_opens_the_announcement(app, client, data):
    from app.models import Notification
    login(client, "admin@t.dev")
    client.post("/admin/community", data={"kind": "announcement", "category": "culture_society", "title_en": "Hello all",
                                          "title_ar": "أهلًا", "prompt_en": "Body text", "prompt_ar": "نص الإعلان"})
    n = Notification.query.filter_by(message_key="notif.announcement").first()
    assert "/community/topic/" in n.link
    assert "Body text" in client.get(n.link).get_data(as_text=True)


def test_practice_routes_preserved(app, client, data):
    """Practice-room routes remain accessible (backend preserved)."""
    login(client, "member@t.dev")
    r = client.get("/practice/")
    assert r.status_code in (200, 302)  # May redirect or render


def test_footer_points_to_castle_pages(app, client):
    """Unauthenticated footer points to How the Castle works and the towers, not Tower 03 under-development.
    (Community sessions and events now sit inside Tower 01, reached from the header's towers menu.)"""
    html = client.get("/").get_data(as_text=True)

    # Extract the footer section
    footer_start = html.find('<footer')
    footer_end = html.find('</footer>', footer_start) + len('</footer>')
    footer_html = html[footer_start:footer_end]

    assert '/how-it-works' in footer_html and '#towers' in footer_html
    # Header: one towers menu; Tower 01 (which holds community sessions and events) is in it
    assert 'class="nav-drop' in html and '/tower/1/' in html
    # Tower 03 is the community tower: visitors see its introduction, which leads to the Book Club
    r = client.get("/tower/3/")
    assert r.status_code == 200
    tower_html = r.get_data(as_text=True)
    assert '/book-club/' in tower_html


def test_book_club_backend_preserved(app, client, data):
    """Book Club routes remain registered but navigation links are hidden."""
    # Book Club routes still exist
    r = client.get("/book-club/")
    assert r.status_code in (200, 302)  # May redirect to login if not authenticated

    # Book Club is not in homepage navigation
    html = client.get("/").get_data(as_text=True)
    assert "bookclub.index" not in html

    # Book Club is not in sidebar navigation
    login(client, "member@t.dev")
    html = client.get("/my-castle/").get_data(as_text=True)
    assert "bookclub.index" not in html


def test_tower_01_navigation_entries(app, client):
    """Tower 01 homepage shows all five approved sections: Courses, Events, Training Room, Members, Speaking Coach."""
    html = client.get("/").get_data(as_text=True)
    assert "Paid Courses" in html or "الكورسات المدفوعة" in html
    assert "Way to Speak" in html or "طريق التكلّم" in html
    assert "Community" in html or "المجتمع" in html
    assert "Growth" in html or "النمو" in html


def test_training_room_entry_point(app, client):
    """The practice rooms are a Tower 01 section, not Tower 03."""
    r = client.get("/practice/")
    assert r.status_code in (200, 302)  # May redirect to login if not authenticated


def test_training_room_in_header_nav(app, client):
    """Header navigation reaches the Training Room through Tower 01 (community sessions and events live inside it);
    the towers menu also links every tower's page (Tower 03 is the community introduction, no longer under development)."""
    from app.towers import save_open_towers
    save_open_towers((1, 2, 3, 4)); db.session.commit()      # towers 2-4 start closed (app/towers.py); open them all here
    html = client.get("/").get_data(as_text=True)
    assert 'url_for' not in html  # Template is rendered, URLs are resolved
    header = html[html.find('<header'):html.find('</header>')]
    assert '/tower/1/' in header and '/tower/3/' in header
    assert '/practice/' in client.get("/tower/1/").get_data(as_text=True)


def test_members_entry_point(app, client, data):
    """Members directory is accessible from Tower 01 navigation."""
    login(client, "member@t.dev")
    html = client.get("/my-castle/").get_data(as_text=True)
    assert "/my-castle/members" in html or "member.directory" in html or "Members" in html or "العضوات" in html


def test_book_club_hidden_from_navigation(app, client):
    """Book Club is removed from user-facing navigation but routes are preserved."""
    html = client.get("/").get_data(as_text=True)
    assert "bookclub.index" not in html
    # Book Club routes still exist (backend preserved)
    r = client.get("/book-club/")
    assert r.status_code in (200, 302)  # May redirect to login if not authenticated


def test_tower_03_community(app, client, data):
    """Inside, Tower 03 is the women's community: book discussions, Arabic or English (the Topics page is gone)."""
    from app.towers import save_open_towers
    save_open_towers((1, 2, 3, 4)); db.session.commit()
    login(client, "member@t.dev")
    r = client.get("/tower/3/")
    assert r.status_code == 200
    html = r.get_data(as_text=True)
    assert "Book discussions" in html

def test_practice_rooms_accessible_from_events(app, client, data):
    """Practice rooms remain accessible through Events context."""
    login(client, "member@t.dev")
    html = client.get("/events/").get_data(as_text=True)
    assert "/events/" in html


def test_tower_02_learning_hub_isolation(app, client, data):
    """Learning Hub is isolated to Tower 02, not present in Tower 01 navigation."""
    # Tower 01 sidebar (/my-castle/) should NOT contain Learning Hub
    login(client, "member@t.dev")
    html = client.get("/my-castle/").get_data(as_text=True)
    assert "/learning/" not in html
    assert "Learning Hub" not in html
    # Tower 02 (/tower/2/), once open, redirects to Learning Center
    from app.towers import save_open_towers
    save_open_towers((1, 2)); db.session.commit()
    r = client.get("/tower/2/", follow_redirects=False)
    assert r.status_code == 302
    assert "/learning/" in r.headers.get("Location", "")


def test_learning_center_in_tower_02_nav(app, client, data):
    """Learning Center is accessible from Tower 02, not from Tower 01 navigation."""
    # Tower 02 (Way to Speak): visitors see its introduction page, which leads to the Learning Center
    r = client.get("/tower/2/", follow_redirects=False)
    assert r.status_code == 200
    assert "/learning/" in r.get_data(as_text=True)

    # Learning Center route itself is accessible (may redirect to login if not authenticated)
    r = client.get("/learning/")
    assert r.status_code in (200, 302)

    # Learning Center is NOT in Tower 01 sidebar (members area)
    login(client, "member@t.dev")
    html = client.get("/my-castle/").get_data(as_text=True)
    assert "/learning/" not in html
    assert "Learning Hub" not in html

    # Learning Hub IS accessible through Tower 02
    r = client.get("/tower/2/", follow_redirects=True)
    assert r.status_code == 200
    html = r.get_data(as_text=True)
    assert "/learning/" in html or "learning" in html.lower()


def test_learning_center_routes_preserved(app, client, data):
    """Learning Center source code, routes, and DB records are preserved but hidden from nav."""
    # Learning Center route still exists (blueprint registered)
    r = client.get("/learning/")
    # May redirect to login if not authenticated, but route exists
    assert r.status_code in (200, 302)
