"""Teachers and anyone the trainer ticks take no part in the daily partner pairs; pairs already made follow."""
from datetime import timedelta

from app.courses.partners import day_seconds, leave_out, pairs_for, partner_students, seats, sweep
from app.extensions import db
from app.models import (Enrollment, Instructor, LessonProgress, Notification, PartnerPair, PracticeRoom, Role, User,
                        VoiceSession)
from app.models.base import utcnow
from tests.conftest import login
from tests.test_partner_away import as_user, day, enter
from tests.test_partners import SUN


def _groups(ls):
    return sorted(sorted(p.ids()) for p in PartnerPair.query.filter_by(lesson_id=ls.id) if p.ids())


def _tick(client, p, b, ls, out):
    """The trainer ticks these users (and nobody else) and saves."""
    as_user(client, User.query.filter_by(email="trainer@t.dev").one().id)
    rows = Enrollment.query.filter_by(batch_id=b.id).all()
    r = client.post(f"/admin/programs/{p.id}/partners", data={
        "action": "leave_out", "lesson": ls.id, "seat": [e.id for e in rows],
        "out": [e.id for e in rows if e.user_id in out]}, follow_redirects=True)
    assert r.status_code == 200
    return r.get_data(as_text=True)


def test_two_teachers_out_their_partners_meet_and_other_pairs_stay(app, client, data):
    p, b, ls, pairs = day(app, client, data, 6)
    t1, t2 = pairs[0].ids()[0], pairs[1].ids()[0]
    s1, s2, untouched = pairs[0].ids()[1], pairs[1].ids()[1], sorted(pairs[2].ids())
    html = _tick(client, p, b, ls, {t1, t2})
    assert html.count("checked") == 2
    assert _groups(ls) == sorted([sorted([s1, s2]), untouched])
    told = {n.user_id for n in Notification.query.filter_by(message_key="notif.partner_changed")}
    assert told == {s1, s2}
    assert "partner-room" not in _lesson(client, t1, ls)
    # saving again changes nothing; taking the tick off brings her back
    _tick(client, p, b, ls, {t1, t2})
    assert Notification.query.filter_by(message_key="notif.partner_changed").count() == 2
    _tick(client, p, b, ls, {t2})
    assert t1 in sum(_groups(ls), []) and t2 not in sum(_groups(ls), [])


def _lesson(client, uid, ls):
    as_user(client, uid)
    return client.get(f"/courses/lesson/{ls.id}").get_data(as_text=True)


def test_one_teacher_out_makes_a_trio(app, client, data):
    p, b, ls, pairs = day(app, client, data, 4)
    teacher, left = pairs[0].ids()
    _tick(client, p, b, ls, {teacher})
    assert _groups(ls) == [sorted(pairs[1].ids())] and len(_groups(ls)[0]) == 3 and left in _groups(ls)[0]


def test_minutes_and_finished_calls_of_today_are_kept(app, client, data):
    p, b, ls, pairs = day(app, client, data, 6)
    (t1, s1), (t2, s2) = pairs[0].ids(), pairs[1].ids()
    enter(client, s1, ls)
    enter(client, s2, ls)
    old = pairs[0].room_id
    db.session.add(VoiceSession(user_id=s1, room_id=old, sid="a", seconds=6 * 60))           # not enough yet
    db.session.add(VoiceSession(user_id=s2, room_id=pairs[1].room_id, sid="b", seconds=11 * 60))
    db.session.commit()
    sweep()
    _tick(client, p, b, ls, {t1, t2})
    # s2 finished with the teacher: left in peace. s1 joins the pair that still has its call to do
    assert LessonProgress.query.filter_by(lesson_id=ls.id, user_id=s2).one().status == "completed"
    assert [s2] in _groups(ls) and sorted(pairs[2].ids()) in _groups(ls) and s1 in pairs[2].ids()
    assert {n.user_id for n in Notification.query.filter_by(message_key="notif.partner_changed")} == set(pairs[2].ids())
    assert day_seconds(s1, ls.id, b.id) == 6 * 60
    assert not db.session.get(PracticeRoom, old).is_open
    as_user(client, t1)
    assert client.get(f"/courses/lesson/{ls.id}/partner-room").headers["Location"].endswith(f"/courses/lesson/{ls.id}")
    enter(client, s1, ls)
    db.session.add(VoiceSession(user_id=s1, room_id=pairs[2].room_id, sid="c", seconds=5 * 60))
    db.session.commit()
    sweep()
    assert LessonProgress.query.filter_by(lesson_id=ls.id, user_id=s1).one().status == "completed"


def test_joining_a_running_call_gives_it_more_time(app, client, data):
    p, b, ls, pairs = day(app, client, data, 4)
    enter(client, pairs[1].ids()[0], ls)
    room = pairs[1].room
    room.duration_minutes, room.ends_at = 30, utcnow() + timedelta(minutes=20)
    before = room.ends_at
    db.session.commit()
    _tick(client, p, b, ls, {pairs[0].ids()[0]})
    assert (room.capacity, room.duration_minutes, room.ends_at - before) == (3, 40, timedelta(minutes=10))


def test_team_accounts_are_left_out_by_themselves(app, client, data):
    p, b, ls, pairs = day(app, client, data, 6)
    t1, t2 = pairs[0].ids()[0], pairs[1].ids()[0]
    db.session.get(User, t1).role = Role.query.filter_by(name="trainer").one()
    db.session.add(Instructor(display_name="Ms", user_id=t2))
    db.session.commit()
    pairs_for(ls, b)                       # the next look at the day is enough, also for pairs made before
    db.session.commit()
    assert not {t1, t2} & set(sum(_groups(ls), [])) and len(_groups(ls)) == 2
    assert not {t1, t2} & set(partner_students(b))
    # nobody can put them in, not even with an old choice on the seat
    for e in Enrollment.query.filter_by(user_id=t1):
        e.no_partner = False
    ids = {e.user_id: e.id for e, _o, _a in seats(b)}
    leave_out(b, set(ids.values()), {ids[t2]})
    db.session.commit()
    pairs_for(ls, b)
    assert not {t1, t2} & set(sum(_groups(ls), []))


def test_coming_days_made_early_are_made_again_and_closed_days_stay(app, client, data):
    p, b, ls, pairs = day(app, client, data, 6)
    from app.models import Lesson
    sun = Lesson.query.filter_by(week_no=1, slot="partner", weekday=SUN).one()
    sun.publish_at, sun.due_at = utcnow() + timedelta(days=1), utcnow() + timedelta(days=2)
    db.session.commit()
    pairs_for(sun, b)
    ls.publish_at, ls.due_at = utcnow() - timedelta(days=30), utcnow() - timedelta(days=29)
    db.session.commit()
    past, out = _groups(ls), set(pairs[0].ids()[:1]) | set(pairs[1].ids()[:1])
    _tick(client, p, b, sun, out)
    assert _groups(ls) == past
    sun.publish_at = utcnow() - timedelta(hours=1)
    pairs_for(sun, b)
    assert [len(x) for x in _groups(sun)] == [2, 2] and not out & set(sum(_groups(sun), []))
    assert not Notification.query.filter_by(message_key="notif.partner_changed").count()     # nothing was shown yet


def test_students_cannot_change_who_is_left_out(app, client, data):
    p, b, ls, pairs = day(app, client, data, 4)
    login(client, "member@t.dev")
    e = Enrollment.query.filter_by(batch_id=b.id).first()
    assert client.post(f"/admin/programs/{p.id}/partners", data={"action": "leave_out", "seat": e.id, "out": e.id}).status_code in (302, 403)
    assert db.session.get(Enrollment, e.id).no_partner is None
