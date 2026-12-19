"""Towers: her profile card in every tower with the same achievement hours; Tower 2 (Way to Speak) lists the
weekly / monthly challenges she finished and adds their minutes to her hours; Tower 1 opens a course and its
resources only once her payment is confirmed. Any member can enter any tower."""
from datetime import date, timedelta

from app.extensions import db
from app.models import Challenge, ChallengeEntry, Enrollment, LearningResource, Program, CourseModule, Lesson
from app.models.base import utcnow
from app.journey import practice_time, recent_practice
from app.models import User
from tests.conftest import login
from tests.test_voice import Fresh


def _challenge(**kw):
    d = dict(skill="pronunciation", period="weekly", title_en="TH week", title_ar="أسبوع TH", task_en="Record it",
             task_ar="سجّلي", starts_on=date.today(), ends_on=date.today() + timedelta(days=6), is_published=True)
    d.update(kw)
    c = Challenge(**d)
    db.session.add(c)
    db.session.commit()
    return c


def test_finished_challenge_adds_minutes_to_hours(app, data):
    weekly = _challenge()
    monthly = _challenge(period="monthly", title_en="Grammar month", minutes=45, ends_on=date.today() + timedelta(days=29))
    m = Fresh(app.test_client()); login(m, "member@t.dev")
    user = db.session.get(User, data["member"])
    before = practice_time(user)["total"]
    m.post(f"/learning/challenges/{weekly.id}/join")
    assert practice_time(user)["total"] == before                     # joined only: nothing yet
    m.post(f"/learning/challenges/{weekly.id}/submit", data={"answer": "I think these three things"})
    m.post(f"/learning/challenges/{monthly.id}/submit", data={"answer": "I have never been to Japan."})
    tm = practice_time(user)
    assert tm["total"] == before + 30 + 45 and tm["week"] >= 75       # weekly default 30, monthly set to 45
    assert {r["kind"] for r in recent_practice(user)} == {"challenge"}

    html = m.get("/learning/").get_data(as_text=True)                 # Tower 2: her card with the challenges
    assert "Challenges you finished" in html and "TH week" in html and "Grammar month" in html
    assert "+30 min" in html and "+45 min" in html and "1 h 15 min" in html


def test_profile_card_in_every_tower_same_hours(app, data):
    c = _challenge()
    db.session.add(ChallengeEntry(challenge_id=c.id, user_id=data["member"], status="done", done_at=utcnow()))
    db.session.commit()
    m = Fresh(app.test_client()); login(m, "member@t.dev")
    for url in ("/tower/1/", "/learning/", "/tower/3/", "/tower/4/"):
        html = m.get(url).get_data(as_text=True)
        assert 'class="tp-card"' in html, url
        assert "Sara Member" in html and "<strong>00</strong>" in html and '<strong class="tp-min">30</strong>' in html, url
    assert m.get("/tower/2/").status_code == 302                       # Tower 2 = the learning center
    guest = Fresh(app.test_client()).get("/tower/1/").get_data(as_text=True)
    assert "tp-guest" in guest and "Sara Member" not in guest


def test_tower1_course_opens_only_after_payment(app, data):
    p = db.session.get(Program, data["program"])
    mod = CourseModule(program=p, title_en="Week 1", title_ar="الأسبوع 1")
    ls = Lesson(module=mod, title_en="Hello", title_ar="مرحبا")
    res = LearningResource(category="grammar", title_en="Course notes", title_ar="ملاحظات الكورس", program=p)
    db.session.add_all([mod, ls, res])
    e = Enrollment(user_id=data["member"], batch_id=data["batch"], status="pending")
    db.session.add(e)
    db.session.commit()
    m = Fresh(app.test_client()); login(m, "member@t.dev")

    r = m.get("/courses/speaking-course")
    assert r.status_code == 302 and "/programs/speaking-course" in r.headers["Location"]
    assert m.get(f"/courses/lesson/{ls.id}").status_code == 403
    assert "Course notes" not in m.get("/learning/").get_data(as_text=True)
    detail = m.get("/programs/speaking-course").get_data(as_text=True)
    assert "Awaiting payment confirmation" in detail and "/courses/speaking-course" not in detail
    t1 = m.get("/tower/1/").get_data(as_text=True)
    assert "Awaiting payment" in t1 and "Speaking Course" in t1

    e.status = "active"                                                  # the team confirms her payment
    db.session.commit()
    assert m.get("/courses/speaking-course").status_code == 200
    assert m.get(f"/courses/lesson/{ls.id}").status_code == 200
    assert "Course notes" in m.get("/learning/").get_data(as_text=True)
    assert "Payment confirmed" in m.get("/tower/1/").get_data(as_text=True)


def test_admin_sets_challenge_minutes(app, data):
    a = Fresh(app.test_client()); login(a, "admin@t.dev")
    a.post("/admin/challenges", data={"skill": "grammar", "period": "weekly", "title_en": "Short one", "title_ar": "قصير",
                                      "starts_on": date.today().isoformat(), "minutes": "20", "is_published": "1"})
    c = Challenge.query.one()
    assert c.minutes == 20 and c.practice_minutes() == 20
    assert "+20 min to your hours" in a.get(f"/learning/challenges/{c.id}").get_data(as_text=True)


def test_switch_towers_from_any_tower_and_profile(app, data):
    m = Fresh(app.test_client()); login(m, "member@t.dev")
    for url, here in (("/tower/1/", "/tower/1/"), ("/learning/", "/tower/2/"), ("/tower/3/", "/tower/3/"),
                      ("/tower/4/", "/tower/4/"), (f"/my-castle/members/{data['member']}", None), ("/my-castle/", None)):
        html = m.get(url).get_data(as_text=True)
        assert 'class="tw-nav"' in html, url
        for n in (1, 2, 3, 4):
            assert f'href="/tower/{n}/"' in html, (url, n)
        if here:
            assert f'href="{here}" aria-current="page"' in html, url


def test_founding_month_then_locked_with_founder_title(app, data):
    from datetime import timedelta
    u = db.session.get(User, data["member"])
    u.founding_at = utcnow() - timedelta(days=3)
    u.founding_until = utcnow() + timedelta(days=27)
    u.membership_status, u.trial_ends_at = "trial", utcnow() - timedelta(days=1)
    db.session.commit()
    m = Fresh(app.test_client()); login(m, "member@t.dev")
    html = m.get("/tower/3/").get_data(as_text=True)
    assert "Founding member&#39;s free month" in html or "Founding member's free month" in html
    u.founding_until = utcnow() - timedelta(days=1)               # the free month is over: features lock
    db.session.commit()
    html = m.get("/tower/3/").get_data(as_text=True)
    assert "Extra features open with a membership" in html and "Founder" in html
    assert m.get("/learning/").status_code == 302                  # gated features need a membership again


def test_tower1_challenge_only_for_confirmed_seats_and_announced(app, data):
    from app.models import Notification
    from app.learning.announce import announce_challenges
    free = _challenge(title_en="Free one")
    paid = _challenge(title_en="Collaborators only", program_id=data["program"])
    e = Enrollment(user_id=data["member"], batch_id=data["batch"], status="pending")
    db.session.add(e)
    db.session.commit()
    m = Fresh(app.test_client()); login(m, "member@t.dev")
    html = m.get("/learning/").get_data(as_text=True)
    assert "Free one" in html and "Collaborators only" not in html
    assert m.get(f"/learning/challenges/{paid.id}").status_code == 404
    with app.test_request_context():
        assert announce_challenges() == 2 and announce_challenges() == 0          # once each
    told = {n.user_id for n in Notification.query.filter_by(message_key="notif.challenge_new")}
    assert data["member"] in told and data["member2"] in told
    paid_told = Notification.query.filter_by(message_key="notif.challenge_new", link=f"/learning/challenges/{paid.id}").count()
    assert paid_told == 0                                                         # nobody has a confirmed seat yet
    e.status = "active"
    db.session.commit()
    assert "Collaborators only" in m.get("/learning/").get_data(as_text=True)
    assert m.get(f"/learning/challenges/{paid.id}").status_code == 200
