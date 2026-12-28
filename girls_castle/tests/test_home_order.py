"""The member's home page: her course first, then what comes next, then folded groups (Abeer, 2026-12-28)."""
from datetime import timedelta

from app.extensions import db
from app.models import Batch, CourseModule, Enrollment, Event, EventRSVP, Lesson, LessonProgress, Session
from app.models.base import utcnow
from tests.conftest import login


def _seat(data, status="active", tasks=0, batch="batch"):
    b = db.session.get(Batch, data[batch])
    db.session.add(Enrollment(user_id=data["member"], batch_id=b.id, status=status))
    out = []
    if tasks:
        m = CourseModule(program=b.program, title_en="W", title_ar="أ", position=1)
        out = [Lesson(module=m, kind="task", title_en=f"Task {n}", title_ar=f"مهمة {n}", publish_at=utcnow()) for n in range(tasks)]
        db.session.add_all([m, *out])
    db.session.commit()
    return out


def _home(client):
    login(client, "member@t.dev")
    page = client.get("/my-castle/?lang=en").get_data(as_text=True)
    return page[page.index('<main id="main">'):page.index("</main>")]


def test_course_and_todays_tasks_come_first(app, client, data):
    done, open_, *_ = _seat(data, tasks=7)
    db.session.add(LessonProgress(user_id=data["member"], lesson_id=done.id, status="completed"))
    db.session.commit()
    page = _home(client)
    card = page[page.index('class="hm-course"'):page.index("</section>")]
    assert 'href="/courses/speaking-course"' in card and f'href="/courses/lesson/{open_.id}"' in card
    assert "1 of 7" in card and "More tasks today (2)" in card and card.count("is-done") == 1
    before = page[:page.index('class="hm-course"')]
    assert "<section class=\"panel" not in before and "tw-nav" not in before and "data-slides" not in before
    # everything else is still there, inside the folded groups, and the course is not listed a second time
    folds = page[page.index("hm-folds"):]
    for part in ('id="invite"', "tw-nav", "data-slides", "honor-card", "journey-h", "/my-castle/activity"):
        assert part in folds, part
    assert "<details class=\"hm-fold\"" in folds and " open>" not in folds
    assert page.count('href="/courses/speaking-course"') == 1


def test_waiting_seat_shows_no_course_content(app, client, data):
    task, = _seat(data, status="pending", tasks=1)
    page = _home(client)
    assert "Waiting for payment" in page or "payment" in page.lower()
    assert "hm-course" not in page and f"/courses/lesson/{task.id}" not in page


def test_member_without_a_course_is_invited_and_the_team_is_not(app, client, data):
    page = _home(client)
    assert "Start a course in the castle" in page and 'href="/programs/speaking-course"' in page and "/placement/" in page
    client.post("/auth/logout"); login(client, "trainer@t.dev")
    assert "hm-course" not in client.get("/my-castle/").get_data(as_text=True)


def test_course_without_lessons_yet(app, client, data):
    _seat(data)
    page = _home(client)
    assert "hm-course" in page and 'href="/programs/speaking-course"' in page and "hm-ring" not in page


def test_two_courses_list_tasks_of_the_first_only(app, client, data):
    a, = _seat(data, tasks=1)
    b, = _seat(data, tasks=1, batch="batch2")
    page = _home(client)
    assert page.count('class="hm-course"') == 2
    assert (f"/courses/lesson/{a.id}" in page) != (f"/courses/lesson/{b.id}" in page)


def test_next_event_next_session_and_the_rest(app, client, data):
    _seat(data)
    now = utcnow()
    db.session.add_all([Session(batch_id=data["batch"], title=f"Live {n}", starts_at=now + timedelta(days=n)) for n in (1, 2)])
    evs = [Event(kind="official", title=f"Club {n}", starts_at=now + timedelta(hours=n), created_by_id=data["admin"]) for n in (1, 2)]
    db.session.add_all(evs); db.session.flush()
    db.session.add_all([EventRSVP(event_id=e.id, user_id=data["member"]) for e in evs]); db.session.commit()
    page = _home(client)
    top, rest = page[page.index("hm-next"):page.index("hm-more")], page[page.index("hm-more"):]
    assert "Club 1" in top and "Live 1" in top and "Club 2" not in top and "Live 2" not in top
    assert "More dates (2)" in rest and "Club 2" in rest and "Live 2" in rest and "Club 1" not in rest
