"""The daily partner call and the live sessions of the weekly plan (app/courses/week_plan.py).

Partner call
------------
The batch's students (seat confirmed) are put in pairs that stay the SAME for the whole week (Saturday to Friday), with
a new partner every week: a round-robin ("circle") schedule, taking the turn whose pairs met the least in the weeks
before. With an odd number one pair becomes a trio. Each day has its own rows, made the first time anyone opens that
day's task: a copy of the week's latest day (week_groups), so what changes the week's pairs carries on by itself:
- the trainer's swap lasts from that day to the end of the week.
- a student who joins mid-week goes into the smallest pair (two new ones make a pair) and stays there.
- "my partner is absent" (partner_away.py) moves her for that day only; the next day she is back with her own partner.
  When the same partner is absent for a second day of the week, the student who came stays with the pair she joined,
  and the absent one is added to another pair as an extra, so nobody depends on her for the rest of the week.
Looking at a coming day on the trainer's page saves nothing; only a swap there does.
Each pair gets a private voice room (PracticeRoom.kind == "pair", only the pair and the team can enter). The task
counts as done by itself once she has talked for the template's minutes in that room (voice time, VoiceSession). When
she talked with someone else instead, she presses "Done" herself (courses.partner_done). When a partner does not come:
partner_away.py.

Who is left out: the team (trainer / admin accounts, and accounts linked to a trainer's page), always, even with a
confirmed seat in the batch, and anyone the trainer ticks on the pairs page (Enrollment.no_partner). Whoever leaves the call is
taken out of the pairs that are already made (_drop_left_out): days that have not opened are made again from the
start; on an open day only the students left alone get new partners, and minutes already talked still count.

How long: a pair's call lasts CALL_MINUTES at most, and longer by EXTRA_MINUTES for each partner more (three: 40, four:
50). The clock starts when two of them are in the voice call, never while one is waiting, and grows by itself when
someone joins. Anyone in the call can press "extend" (extend_call): EXTEND_MINUTES each time, EXTENDS_MAX times in one
call, and the others see who added them. When the time is up the room closes; it opens again only while one of them has not finished the task.

Live session
------------
A live-session slot is a batch Session (time, length, attendance). Its join page opens the trainer's external link
(Zoom / Meet) when there is one, otherwise the batch's private platform room. For the platform room attendance is
taken by itself from voice time; for an external link the trainer marks it as before. Either way the lesson counts
as done for a student marked present or late.
"""
from datetime import timedelta

from ..extensions import db
from ..models.base import utcnow

CALL_MINUTES = 30
EXTRA_MINUTES = 10
EXTEND_MINUTES = 10           # what one press of "extend the call" adds
EXTENDS_MAX = 3
LIVE_OPEN_BEFORE = timedelta(minutes=15)
LIVE_PRESENT_MINUTES = 10     # voice time in the platform room that counts as "present" (or half the session if shorter)


# ---------------------------------------------------------------- who is in the batch
def batch_students(batch):
    from ..models import Enrollment, PAID_ENROLLMENT
    return sorted({e.user_id for e in Enrollment.query.filter(Enrollment.batch_id == batch.id,
                                                              Enrollment.status.in_(PAID_ENROLLMENT))})


def seats(batch):
    """The batch's confirmed seats: [(enrollment, left out of the partner calls?, left out by itself?)]. By itself =
    she is on the team, not a student: she is never paired, whatever is ticked on the pairs page (no_partner)."""
    from ..models import Enrollment, Instructor, PAID_ENROLLMENT, User
    team = {uid for (uid,) in db.session.query(Instructor.user_id).filter(Instructor.user_id.isnot(None))}
    out = []
    for e in (Enrollment.query.options(db.joinedload(Enrollment.user).joinedload(User.role))
              .filter(Enrollment.batch_id == batch.id, Enrollment.status.in_(PAID_ENROLLMENT))):
        auto = e.user_id in team or e.user.is_staff or e.user.has_role("trainer")
        out.append((e, bool(auto or e.no_partner), auto))
    return out


def partner_students(batch):
    """The students who take part in the partner calls."""
    return sorted({e.user_id for e, out, _auto in seats(batch) if not out})


def student_batch(user_id, program):
    """Her batch in this course that the weekly plan follows (or None)."""
    from .week_plan import plan_batch
    from ..models import Enrollment, PAID_ENROLLMENT
    b = plan_batch(program)
    if b and Enrollment.query.filter(Enrollment.batch_id == b.id, Enrollment.user_id == user_id,
                                     Enrollment.status.in_(PAID_ENROLLMENT)).first():
        return b
    return None


# ---------------------------------------------------------------- pairs
def round_robin(ids, turn):
    """Pairs for one week: circle method, turned `turn` steps. Odd count: the one left over joins the last pair."""
    ids = list(ids)
    if len(ids) < 2:
        return [ids] if ids else []
    bye = len(ids) % 2 == 1
    if bye:
        ids.append(None)
    n = len(ids)
    rounds = n - 1
    r = turn % rounds
    rest = ids[1:]
    rest = rest[-r:] + rest[:-r] if r else rest
    circle = [ids[0]] + rest
    pairs, alone = [], None
    for i in range(n // 2):
        a, b = circle[i], circle[n - 1 - i]
        if a is None or b is None:
            alone = a if b is None else b
            continue
        pairs.append([a, b])
    if alone is not None:
        pairs[-1].append(alone)
    return pairs


def _week_days(ls):
    """The partner-call lessons of this lesson's week, Saturday first."""
    from .week_plan import SAT_FIRST, planned_lessons
    return sorted((x for x in planned_lessons(ls.module.program) if x.slot == "partner" and x.week_no == ls.week_no),
                  key=lambda x: (SAT_FIRST.index(x.weekday), x.id))


def _new_week(ls, batch, students):
    """The pairs of a week that has none yet: the turn of the circle whose pairs were together least before."""
    from collections import Counter
    from itertools import combinations
    from ..models import Lesson, PartnerPair
    met = Counter()
    for p in PartnerPair.query.join(Lesson, Lesson.id == PartnerPair.lesson_id).filter(
            PartnerPair.batch_id == batch.id, Lesson.week_no < ls.week_no):
        met.update(combinations(sorted(p.ids()), 2))
    rounds = max(1, len(students) - 1 + len(students) % 2)
    first = ls.week_no - 1
    turns = [round_robin(students, first + k) for k in range(rounds)]
    return min(turns, key=lambda groups: sum(met[c] for g in groups for c in combinations(sorted(g), 2)))


def week_groups(ls, batch, students):
    """Who calls whom on a day that has no pairs yet: the same as on the week's latest day before it (or, when that one
    was never opened, the first open day after it), without that day's one-day moves."""
    from ..models import PartnerPair
    days = _week_days(ls)
    at = next((i for i, x in enumerate(days) if x.id == ls.id), 0)
    for src in days[:at][::-1] + [x for x in days[at + 1:] if x.is_released()]:
        rows = PartnerPair.query.filter_by(lesson_id=src.id, batch_id=batch.id).order_by(PartnerPair.id).all()
        if any(p.ids() for p in rows):
            break
    else:
        return _new_week(ls, batch, students)
    gone = _absent_again(src, days, batch) & set(students)
    groups = _carry_on(src, rows, students, gone)
    if gone and max(map(len, groups), default=0) > 4:       # too few pairs to spread her partners over
        groups = _carry_on(src, rows, students, set())
    return groups


def _absent_again(src, days, batch):
    """Students somebody waited for in vain on this day and on an earlier day of the same week."""
    from ..models import LessonProgress, PartnerMove
    before = [x.id for x in days[:days.index(src)]]
    named = {}
    for m in PartnerMove.query.filter(PartnerMove.batch_id == batch.id, PartnerMove.lesson_id.in_(before + [src.id])):
        named.setdefault(m.lesson_id, set()).update(m.absent())
    today = named.pop(src.id, set())
    came = {uid for (uid,) in db.session.query(LessonProgress.user_id).filter_by(lesson_id=src.id, status="completed")}
    return (today & set().union(*named.values())) - came


def _carry_on(src, rows, students, gone):
    from ..models import PartnerMove
    home = {}
    for m in PartnerMove.query.filter(PartnerMove.lesson_id == src.id, PartnerMove.to_pair_id.isnot(None)).order_by(PartnerMove.id):
        home.setdefault(m.user_id, m.from_pair_id)
    groups, now_in, free = {p.id: [] for p in rows}, {}, set(students) - gone
    for p in rows:
        for uid in p.ids():
            if uid in free and uid not in now_in:
                now_in[uid] = p.id
                groups[home.get(uid) if home.get(uid) in groups else p.id].append(uid)
    if gone:            # whoever moved away from her stays where she went
        for uid, pid in now_in.items():
            if groups.get(home.get(uid)) == [uid]:
                groups[home[uid]] = []
                groups[pid].append(uid)
    loose = [g[0] for g in groups.values() if len(g) == 1] + sorted(free - set(now_in))
    out = [g for g in groups.values() if len(g) > 1]
    while len(loose) > 1:
        out.append([loose.pop(0), loose.pop(0)])
    for uid in loose + sorted(gone):
        if out:
            min(out, key=len).append(uid)
        else:
            out.append([uid])
    return out


def _locked_rows(ls, batch):
    """The day's pairs, one request at a time (as partner_away.join_other): read again what another one just made."""
    from ..models import Lesson, PartnerPair
    db.session.query(Lesson.id).filter_by(id=ls.id).with_for_update().one()
    return (PartnerPair.query.filter_by(lesson_id=ls.id, batch_id=batch.id).order_by(PartnerPair.id)
            .populate_existing().all())


def pairs_for(ls, batch, create=True):
    """The day's pairs for this partner-call lesson (made once, then kept). A student whose seat was confirmed after
    the pairs were made is added to them, so she can do the day's call too."""
    from ..models import PartnerPair
    rows = PartnerPair.query.filter_by(lesson_id=ls.id, batch_id=batch.id).order_by(PartnerPair.id).all()
    if not create or (rows and ls.is_closed()):
        return rows
    here = seats(batch)
    students = sorted({e.user_id for e, out, _auto in here if not out})
    left_out = {e.user_id for e, out, _auto in here if out}
    if any(i in left_out for p in rows for i in p.ids()):
        rows = _drop_left_out(ls, batch, left_out)
    if not rows or set(students) - {i for p in rows for i in p.ids()}:
        rows = _locked_rows(ls, batch)
    if rows:
        return _add_newcomers(rows, ls, batch, students)
    for group in week_groups(ls, batch, students):
        if len(group) < 2:
            continue
        row = PartnerPair(lesson_id=ls.id, batch_id=batch.id, user_ids=",".join(map(str, group)))
        db.session.add(row)
        rows.append(row)
    db.session.flush()
    return rows


def _write(pair, ids):
    """Set who is in a pair, and keep its room in step: seats, open or not, and more time when a running call grows."""
    pair.user_ids = ",".join(map(str, ids))
    room = pair.room
    if room is None:
        return
    room.capacity = max(len(ids), 1)
    if not ids:
        room.is_open = False
    if room.ends_at and room.ends_at > utcnow():
        more = pair_minutes(pair) - (room.duration_minutes or 0)
        if more > 0:
            room.duration_minutes = (room.duration_minutes or 0) + more
            room.ends_at += timedelta(minutes=more)


def _drop_left_out(ls, batch, left_out):
    """Take whoever is left out of the partner calls out of the day's pairs. Returns the rows ([] = make them anew).

    A student left alone who has not finished gets a partner: two of them together, the last one joins the smallest
    pair (three). The other pairs stay as they are, and a pair that lost everyone stays as an empty row, because the
    minutes talked in its room are counted through it (day_seconds)."""
    from ..models import LessonProgress, PartnerMove, RoomMember
    from ..services import notify
    rows = _locked_rows(ls, batch)
    if not ls.is_released() and not any(p.room_id for p in rows):
        for p in rows:
            db.session.delete(p)
        db.session.flush()
        return []
    changed, alone = set(), []
    finished = {uid for (uid,) in db.session.query(LessonProgress.user_id).filter_by(lesson_id=ls.id, status="completed")}
    for p in rows:
        ids = [i for i in p.ids() if i not in left_out]
        if len(ids) == len(p.ids()):
            continue
        for uid in left_out.intersection(p.ids()):
            PartnerMove.query.filter_by(lesson_id=ls.id, user_id=uid, to_pair_id=None).delete()
            if p.room_id:
                RoomMember.query.filter_by(room_id=p.room_id, user_id=uid).delete()
        _write(p, ids)
        changed.update(ids)
        if len(ids) == 1 and ids[0] not in finished:
            alone.append(p)
    while alone:
        p = alone.pop(0)
        uid = p.ids()[0]
        others = alone[:1] or [q for q in rows if q is not p and q.ids()]
        if not others:
            break
        target = min(others, key=lambda q: (finished.issuperset(q.ids()), len(q.ids()), q.id))
        if target in alone:
            alone.remove(target)
        _write(p, [])
        if p.room_id:
            RoomMember.query.filter_by(room_id=p.room_id, user_id=uid).delete()
        _write(target, target.ids() + [uid])
        PartnerMove.query.filter(PartnerMove.lesson_id == ls.id, PartnerMove.to_pair_id.is_(None),
                                 PartnerMove.user_id.in_(target.ids())).delete()      # she has a partner now
        changed.update(target.ids())
    for uid in changed - finished:
        notify(uid, "notif.partner_changed", f"/courses/lesson/{ls.id}")
    db.session.flush()
    return rows


def leave_out(batch, shown, out):
    """Save the pairs page's ticks: of the enrollment ids `shown`, those in `out` take no part in the partner calls.
    Every day that is still open or to come follows at once. Returns how many seats changed."""
    from .week_plan import planned_lessons
    changed = 0
    for e, was, auto in seats(batch):
        if auto or e.id not in shown or (e.id in out) == was:      # the team: never
            continue
        e.no_partner = True if e.id in out else None
        changed += 1
    if not changed:
        return 0
    db.session.flush()
    for ls in planned_lessons(batch.program):
        if ls.slot != "partner" or ls.is_held() or ls.is_closed():
            continue
        rows = pairs_for(ls, batch, create=False)
        if rows and not ls.is_released() and not any(p.room_id for p in rows):
            for p in rows:          # made early by a look at the page; made again when the day is next opened
                db.session.delete(p)
        elif rows:
            pairs_for(ls, batch)
    db.session.flush()
    return changed


def _add_newcomers(rows, ls, batch, students):
    """Students of the batch who are in no pair yet: two and two together, a single one joins the smallest pair."""
    from ..models import PartnerPair
    paired = {i for p in rows for i in p.ids()}
    new = [i for i in students if i not in paired]
    while len(new) > 1:
        row = PartnerPair(lesson_id=ls.id, batch_id=batch.id, user_ids=f"{new.pop(0)},{new.pop(0)}")
        db.session.add(row)
        rows.append(row)
    if new:         # (a pair everyone moved away from is empty: partner_away.py)
        pair = min([p for p in rows if p.ids()] or rows, key=lambda p: len(p.ids()))
        _write(pair, pair.ids() + [new[0]])
    db.session.flush()
    return rows


def my_pair(user_id, ls, batch):
    return next((p for p in pairs_for(ls, batch) if user_id in p.ids()), None)


def partners_now(user_id):
    """The ids of her partners in this week's calls (latest open day), in the courses she is in. Saves nothing."""
    from ..models import Batch, Enrollment, PAID_ENROLLMENT, PartnerPair
    from .week_plan import plan_batch, planned_lessons
    now, out = utcnow(), set()
    for batch in Batch.query.join(Enrollment).filter(Enrollment.user_id == user_id, Enrollment.status.in_(PAID_ENROLLMENT)):
        if plan_batch(batch.program) != batch or user_id not in partner_students(batch):
            continue
        open_days = [x for x in planned_lessons(batch.program) if x.slot == "partner" and x.publish_at
                     and now - timedelta(days=7) < x.publish_at <= now]
        if not open_days:
            continue
        ls = max(open_days, key=lambda x: x.publish_at)
        groups = [p.ids() for p in PartnerPair.query.filter_by(lesson_id=ls.id, batch_id=batch.id)]
        if not any(groups):
            groups = week_groups(ls, batch, partner_students(batch))
        out |= {i for g in groups if user_id in g for i in g}
    return out - {user_id}


def call_minutes(size, need):
    """The longest a call of this many students lasts. `need` = the minutes that complete the task: whoever joins a
    running call always has that long left, also when the trainer asks for long calls."""
    return max(CALL_MINUTES, need + 5) + max(EXTRA_MINUTES, need) * max(size - 2, 0)


def pair_minutes(pair):
    """How long this pair's call lasts now, with the minutes they added."""
    from .week_plan import load
    return (call_minutes(len(pair.ids()), load(pair.lesson.module.program).get("partner_minutes") or 10)
            + (pair.extra_minutes or 0))


def call_over(pair, now=None):
    """The call's time is up and everyone in it has finished the task: the room stays closed."""
    from ..models import LessonProgress
    room = pair.room
    if room is None or room.ends_at is None or room.ends_at > (now or utcnow()):
        return False
    done = LessonProgress.query.filter(LessonProgress.lesson_id == pair.lesson_id, LessonProgress.status == "completed",
                                       LessonProgress.user_id.in_(pair.ids())).count()
    return done >= len(pair.ids())


def call_clock(room, now=None):
    """Start the clock once two of them are talking. Runs with the room page's own small poll. Commits."""
    from ..models import PartnerPair, VoicePeer
    if room.ends_at is not None:
        return
    now = now or utcnow()
    pair = PartnerPair.query.filter_by(room_id=room.id).first()
    if pair is None or VoicePeer.query.filter(VoicePeer.room_id == room.id, VoicePeer.user_id.in_(pair.ids()),
                                              VoicePeer.last_seen >= now - timedelta(seconds=30)).count() < 2:
        return
    room.duration_minutes = pair_minutes(pair)
    room.ends_at = now + timedelta(minutes=room.duration_minutes)
    db.session.commit()


def _can_extend(pair, now=None):
    room = pair.room
    return bool(room and room.is_open and room.ends_at and room.ends_at > (now or utcnow())
                and (pair.extra_minutes or 0) + EXTEND_MINUTES <= EXTENDS_MAX * EXTEND_MINUTES)


def extend_call(pair, user_id, seen):
    """"Extend the call": one press by anyone in it adds EXTEND_MINUTES for all. `seen` = the added minutes her page
    showed when she pressed, so two of them pressing together add them once. True when added. The caller commits."""
    from ..models import PartnerPair
    if not _can_extend(pair) or not PartnerPair.query.filter_by(id=pair.id, extra_minutes=seen).update(
            {"extra_minutes": seen + EXTEND_MINUTES, "extended_by_id": user_id}, synchronize_session=False):
        return False
    room = pair.room
    db.session.refresh(pair)
    db.session.refresh(room)
    room.duration_minutes = (room.duration_minutes or 0) + EXTEND_MINUTES
    room.ends_at += timedelta(minutes=EXTEND_MINUTES)
    for b in room.breakouts:
        if b.is_open:
            b.ends_at = room.ends_at
    return True


def extend_note(room, user):
    """The "extend the call" box of the room page: {"text", "can", "extra"}; None while no clock is running."""
    from ..i18n import translate as t
    from ..models import PartnerPair
    pair = PartnerPair.query.filter_by(room_id=room.id).first() if room.kind == "pair" else None
    if pair is None or not room.is_open or not room.ends_at:
        return None
    text = t("ext.ask")
    if pair.extra_minutes:
        by = pair.extended_by
        text = (t("ext.by_me") if by is not None and by.id == user.id
                else t("ext.by", name=by.first_name or by.full_name) if by is not None else t("ext.added"))
        text += " " + t("ext.total", n=room.duration_minutes)
        if pair.extra_minutes >= EXTENDS_MAX * EXTEND_MINUTES:
            text += " " + t("ext.last")
    return {"text": text, "can": _can_extend(pair), "extra": pair.extra_minutes}


def pair_room(pair, host_id):
    """The pair's private voice room (made when one of them first opens it)."""
    from ..models import PracticeRoom
    if pair.room is not None and pair.room.ends_at and pair.room.ends_at <= utcnow():
        pair.room.ends_at = pair.room.duration_minutes = None      # a new try: call_over() was asked first
        pair.extra_minutes, pair.extended_by_id = 0, None
    if pair.room is None:
        room = PracticeRoom(title=pair.lesson.title_ar[:160], capacity=len(pair.ids()), host_id=host_id,
                            kind="pair", batch_id=pair.batch_id)
        db.session.add(room)
        db.session.flush()
        pair.room_id = room.id
        pair.room = room
    elif not pair.room.is_open:
        pair.room.is_open = True
    return pair.room


def swap(ls, batch, a, b):
    """Swap two students between their pairs (the trainer), from this day to the end of the week: the days that have
    not opened yet are made again from it. Returns True when done."""
    pairs = pairs_for(ls, batch)
    pa = next((p for p in pairs if a in p.ids()), None)
    pb = next((p for p in pairs if b in p.ids()), None)
    if not pa or not pb or pa is pb:
        return False
    ia, ib = pa.ids(), pb.ids()
    ia[ia.index(a)], ib[ib.index(b)] = b, a
    pa.user_ids, pb.user_ids = ",".join(map(str, ia)), ",".join(map(str, ib))
    for p in (pa, pb):
        if p.room is not None:
            p.room.capacity = len(p.ids())
    days = _week_days(ls)
    for later in days[days.index(ls) + 1:]:
        rows = pairs_for(later, batch, create=False)
        if not later.is_released() and not any(p.room_id for p in rows):
            for p in rows:
                db.session.delete(p)
    db.session.flush()
    return True


def room_allows(room, user):
    """Private course rooms: only the pair / only the batch, with a confirmed seat in it (the team always)."""
    if not room.kind:
        return True
    if user.is_staff or user.has_role("trainer"):
        return True
    from ..models import PartnerPair, Enrollment, PAID_ENROLLMENT
    batch_id = room.batch_id
    if room.kind == "pair":
        pair = PartnerPair.query.filter_by(room_id=room.id).first()
        if pair is None or user.id not in pair.ids():
            return False
        batch_id = pair.batch_id
    return Enrollment.query.filter(Enrollment.batch_id == batch_id, Enrollment.user_id == user.id,
                                   Enrollment.status.in_(PAID_ENROLLMENT)).first() is not None


# ---------------------------------------------------------------- talk time and completion
def day_seconds(user_id, lesson_id, batch_id):
    """Her talk time in this day's call, in every pair room she was in: when she moved to another pair (or the trainer
    swapped her), the minutes of the first room still count."""
    from sqlalchemy import func
    from ..models import PartnerPair, VoiceSession
    rooms = db.session.query(PartnerPair.room_id).filter(PartnerPair.lesson_id == lesson_id, PartnerPair.batch_id == batch_id,
                                                         PartnerPair.room_id.isnot(None))
    return int(db.session.query(func.coalesce(func.sum(VoiceSession.seconds), 0))
               .filter(VoiceSession.user_id == user_id, VoiceSession.room_id.in_(rooms)).scalar() or 0)


def complete(user_id, ls, late=None):
    """Mark a lesson done for her (no request user needed). Returns True when it was newly completed."""
    from ..models import ProgressRecord, User
    from ..services import check_achievements
    from .tasks import progress_row
    prog = progress_row(user_id, ls.id)
    if prog.status == "completed":
        return False
    now = utcnow()
    prog.status, prog.completed_at = "completed", now
    prog.is_late = ls.is_late(now) if late is None else late
    db.session.add(ProgressRecord(user_id=user_id, kind="activity", note=f"Lesson: {ls.title_en}"))
    db.session.flush()
    check_achievements(db.session.get(User, user_id))
    return True


def partner_status(user_id, ls, batch, plan=None):
    """{"pair", "partners" (users), "today" (someone joined this pair for the day only), "seconds", "need"}; completes the task once she talked long enough."""
    from .week_plan import load
    from ..models import PartnerMove, User
    plan = plan or load(batch.program)
    need = (plan.get("partner_minutes") or 10) * 60
    pair = my_pair(user_id, ls, batch)
    secs = day_seconds(user_id, ls.id, batch.id) if pair else 0
    done = False
    if pair and secs >= need and not ls.is_closed():
        done = complete(user_id, ls)
    partners = [db.session.get(User, i) for i in pair.ids() if i != user_id] if pair else []
    today = bool(pair and PartnerMove.query.filter_by(to_pair_id=pair.id).first())
    return {"pair": pair, "partners": [u for u in partners if u], "today": today, "seconds": secs, "need": need, "just_done": done}


# ---------------------------------------------------------------- live sessions
def live_window(sess, now=None):
    now = now or utcnow()
    end = sess.starts_at + timedelta(minutes=sess.duration_minutes or 60)
    return sess.starts_at - LIVE_OPEN_BEFORE <= now <= end + timedelta(minutes=30), end


def live_room(sess, ls, host_id):
    """The batch's platform room for this live session (made when the trainer or a student first joins). Its host is
    the batch's trainer, whoever opens it first (host_id is used only while the batch has no trainer account)."""
    from ..models import PracticeRoom
    if sess.batch and sess.batch.instructor and sess.batch.instructor.user_id:
        host_id = sess.batch.instructor.user_id
    room = PracticeRoom.query.filter_by(kind="live", batch_id=sess.batch_id, title=ls.title_ar[:160]).filter(
        PracticeRoom.created_at >= sess.starts_at - timedelta(hours=2)).first()
    if room is None:
        end = sess.starts_at + timedelta(minutes=(sess.duration_minutes or 60) + 30)
        room = PracticeRoom(title=ls.title_ar[:160], capacity=50, host_id=host_id, kind="live", batch_id=sess.batch_id,
                            duration_minutes=sess.duration_minutes, ends_at=end)
        db.session.add(room)
        db.session.flush()
    return room


def sync_attendance(ls, now=None):
    """After a live session: platform room -> mark present those who talked/listened long enough (never overriding the
    trainer's own marks); any mode -> students marked present or late have the lesson done."""
    from ..models import Attendance, PracticeRoom, VoiceSession
    from ..services import PRESENT
    from sqlalchemy import func
    sess = ls.live_session
    if sess is None:
        return 0
    now = now or utcnow()
    end = sess.starts_at + timedelta(minutes=sess.duration_minutes or 60)
    if now < sess.starts_at + timedelta(minutes=5):
        return 0
    marked = {a.user_id: a for a in sess.attendance}
    if not ls.video_url:       # platform room
        rooms = [r.id for r in PracticeRoom.query.filter_by(kind="live", batch_id=sess.batch_id, title=ls.title_ar[:160])
                 .filter(PracticeRoom.created_at >= sess.starts_at - timedelta(hours=2))]
        need = min(LIVE_PRESENT_MINUTES, max(1, (sess.duration_minutes or 60) // 2)) * 60
        if rooms:
            rows = (db.session.query(VoiceSession.user_id, func.sum(VoiceSession.seconds))
                    .filter(VoiceSession.room_id.in_(rooms)).group_by(VoiceSession.user_id).all())
            for uid, secs in rows:
                if uid in batch_students(sess.batch) and (secs or 0) >= need and uid not in marked:
                    a = Attendance(session_id=sess.id, user_id=uid, status="present")
                    db.session.add(a)
                    marked[uid] = a
    n = 0
    if now >= sess.starts_at:
        for uid, a in marked.items():
            if a.status in PRESENT and complete(uid, ls, late=False):
                n += 1
    db.session.flush()
    return n


def sweep(now=None):
    """Background loop: finish partner calls and live sessions of the last 9 days that reached their condition."""
    from ..models import Lesson, PartnerPair
    now = now or utcnow()
    since = now - timedelta(days=9)
    for ls in Lesson.query.filter(Lesson.slot == "live", Lesson.publish_at >= since, Lesson.publish_at <= now):
        sync_attendance(ls, now)
    for pair in PartnerPair.query.join(Lesson, Lesson.id == PartnerPair.lesson_id).filter(
            Lesson.publish_at >= since, PartnerPair.room_id.isnot(None)):
        from .week_plan import load
        need = (load(pair.lesson.module.program).get("partner_minutes") or 10) * 60
        for uid in pair.ids():
            if day_seconds(uid, pair.lesson_id, pair.batch_id) >= need and not pair.lesson.is_closed(now):
                complete(uid, pair.lesson)
    db.session.commit()
