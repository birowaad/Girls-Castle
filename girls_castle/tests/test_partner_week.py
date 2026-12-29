"""One partner for the whole week: what carries on to the next day of the week, and what does not."""
from datetime import timedelta
from itertools import combinations

import pytest

from app.courses.partners import pairs_for, swap
from app.extensions import db
from app.models import Enrollment, Instructor, Lesson, PartnerMove, PartnerPair
from app.models.base import utcnow
from tests.conftest import login, make
from tests.test_partner_away import day
from tests.test_partners import SAT, SUN

MON, TUE = 0, 1


def groups(ls):
    return sorted(sorted(p.ids()) for p in PartnerPair.query.filter_by(lesson_id=ls.id) if p.ids())


@pytest.fixture
def week(app, client, data):
    """n students -> (program, batch, {(week, weekday): lesson}); Saturday of week 1 is open, the rest is to come."""
    def build(n):
        p, b, sat, _pairs = day(app, client, data, n)
        login(client, "trainer@t.dev")
        for w in (1, 2, 3):
            client.post(f"/admin/programs/{p.id}/weeks", data={
                "action": "week", "week": w, **{f"partner_{d}_text": "Talk" for d in (SAT, SUN, MON, TUE)}})
        calls = {(x.week_no, x.weekday): x for x in Lesson.query.filter_by(slot="partner")}
        for x in calls.values():
            x.publish_at, x.due_at = utcnow() + timedelta(days=5), utcnow() + timedelta(days=6)
        open_(calls[1, SAT])
        return p, b, calls
    return build


def open_(ls):
    ls.publish_at, ls.due_at = utcnow() - timedelta(hours=1), utcnow() + timedelta(days=1)
    db.session.commit()


def opened(ls, b):
    open_(ls)
    pairs_for(ls, b)
    db.session.commit()
    return groups(ls)


def absent(ls, b, uid, moves=True):
    """uid's partners do not come and she joins the first other pair."""
    rows = [p for p in pairs_for(ls, b) if p.ids()]
    mine = next(p for p in rows if uid in p.ids())
    to = next(p for p in rows if p is not mine)
    gone = [i for i in mine.ids() if i != uid]
    db.session.add(PartnerMove(lesson_id=ls.id, batch_id=b.id, user_id=uid, from_pair_id=mine.id,
                               to_pair_id=to.id if moves else None, moved_at=utcnow(), absent_ids=",".join(map(str, gone))))
    if moves:
        mine.user_ids, to.user_ids = ",".join(map(str, gone)), f"{to.user_ids},{uid}"
    db.session.commit()
    return to.ids()


def test_same_all_week_and_new_partner_each_week(week):
    p, b, calls = week(6)
    seen = set()
    for w in (1, 2, 3):
        first = opened(calls[w, SAT], b)
        assert [len(g) for g in first] == [2, 2, 2]
        for d in (SUN, MON, TUE):
            assert opened(calls[w, d], b) == first
        now = {c for g in first for c in combinations(g, 2)}
        assert not now & seen
        seen |= now


def test_odd_batch_keeps_its_trio(week):
    p, b, calls = week(5)
    first = opened(calls[1, SAT], b)
    assert sorted(map(len, first)) == [2, 3] and opened(calls[1, SUN], b) == first
    assert opened(calls[2, SAT], b) != first


def test_new_student_mid_week_joins_a_pair_and_stays(week):
    p, b, calls = week(4)
    first = opened(calls[1, SAT], b)
    new = make("late@t.dev", "member", "Late Member")
    db.session.flush()
    db.session.add(Enrollment(user_id=new.id, batch_id=b.id, status="active"))
    db.session.commit()
    sun = opened(calls[1, SUN], b)
    assert sorted(map(len, sun)) == [2, 3] and any(g in sun for g in first)
    assert opened(calls[1, MON], b) == sun


def test_cancelled_seat_mid_week(week):
    p, b, calls = week(4)
    first = opened(calls[1, SAT], b)
    Enrollment.query.filter_by(batch_id=b.id, user_id=first[0][0]).one().status = "cancelled"
    db.session.commit()
    assert opened(calls[1, SUN], b) == [sorted(first[1] + [first[0][1]])]


def test_absent_one_day_back_to_her_partner_twice_stays(week):
    p, b, calls = week(8)
    first = opened(calls[1, SAT], b)
    came, missing = first[0]
    absent(calls[1, SAT], b, came)
    assert opened(calls[1, SUN], b) == first                # one absence: her own partner again
    new_pair = absent(calls[1, SUN], b, came)
    mon = opened(calls[1, MON], b)
    assert sorted(new_pair) in mon and not any(came in g and missing in g for g in mon)
    assert sorted(map(len, mon)) == [2, 3, 3] and sorted(sum(mon, [])) == sorted(sum(first, []))
    assert opened(calls[1, TUE], b) == mon                  # and it stays so


def test_absent_twice_with_no_open_pair_still_gets_partners(week):
    p, b, calls = week(8)
    came, missing = opened(calls[1, SAT], b)[0]
    absent(calls[1, SAT], b, came, moves=False)
    opened(calls[1, SUN], b)
    absent(calls[1, SUN], b, came, moves=False)
    mon = opened(calls[1, MON], b)
    assert not any(came in g and missing in g for g in mon) and min(map(len, mon)) >= 2


def test_absent_twice_in_a_tiny_batch_keeps_groups_small(week):
    p, b, calls = week(5)
    pair = next(g for g in opened(calls[1, SAT], b) if len(g) == 2)
    absent(calls[1, SAT], b, pair[0])
    opened(calls[1, SUN], b)
    absent(calls[1, SUN], b, pair[0])
    assert pair in opened(calls[1, MON], b)


def test_swap_lasts_to_the_end_of_the_week_and_a_look_ahead_saves_nothing(week, client):
    p, b, calls = week(6)
    first = opened(calls[1, SAT], b)
    login(client, "trainer@t.dev")
    url = f"/admin/programs/{p.id}/partners"
    assert "Member" in client.get(f"{url}?lesson={calls[1, SUN].id}").get_data(as_text=True)
    assert groups(calls[1, SUN]) == []
    client.post(url, data={"lesson": calls[1, MON].id, "a": first[0][0], "b": first[1][0]})     # from Monday on
    monday = groups(calls[1, MON])
    assert monday != first and opened(calls[1, SUN], b) == first
    assert opened(calls[1, MON], b) == opened(calls[1, TUE], b) == monday


def test_swap_today_replaces_a_swap_prepared_for_later(week):
    p, b, calls = week(6)
    first = opened(calls[1, SAT], b)
    assert swap(calls[1, TUE], b, first[0][0], first[1][0])
    assert swap(calls[1, SAT], b, first[0][0], first[2][0])
    db.session.commit()
    assert groups(calls[1, TUE]) == [] and opened(calls[1, SUN], b) == groups(calls[1, SAT]) != first


def test_someone_made_trainer_mid_week_is_out_from_the_next_day(week):
    p, b, calls = week(6)
    first = opened(calls[1, SAT], b)
    db.session.add(Instructor(display_name="Ms", user_id=first[0][0]))
    db.session.commit()
    sun = opened(calls[1, SUN], b)
    assert first[0][0] not in sum(sun, []) and sorted(map(len, sun)) == [2, 3]
