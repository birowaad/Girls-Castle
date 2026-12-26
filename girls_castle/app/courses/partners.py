"""The daily partner call and the live sessions of the weekly plan (app/courses/week_plan.py).

Partner call
------------
Each partner-call day the batch's students (seat confirmed) are put in pairs, with a new partner every day: the
classic round-robin ("circle") schedule over the students sorted by id, turned by one step per day since the batch
started, so everyone meets everyone before anyone repeats. With an odd number one pair becomes a trio. The pairs are
made the first time anyone opens that day's task and are then kept, so the trainer can swap students between pairs.
Each pair gets a private voice room (PracticeRoom.kind == "pair", only the pair and the team can enter). The task
counts as done by itself once she has talked for the template's minutes in that room (voice time, VoiceSession). When
she talked with someone else instead, she presses "Done" herself (courses.partner_done). When a partner does not come:
partner_away.py.

How long: a pair's call lasts CALL_MINUTES at most, and longer by EXTRA_MINUTES for each partner more (three: 40, four:
50). The clock starts when two of them are in the voice call, never while one is waiting, and grows by itself when
someone joins. When the time is up the room closes; it opens again only while one of them has not finished the task.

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
LIVE_OPEN_BEFORE = timedelta(minutes=15)
LIVE_PRESENT_MINUTES = 10     # voice time in the platform room that counts as "present" (or half the session if shorter)


# ---------------------------------------------------------------- who is in the batch
def batch_students(batch):
    from ..models import Enrollment, PAID_ENROLLMENT
    return sorted({e.user_id for e in Enrollment.query.filter(Enrollment.batch_id == batch.id,
                                                              Enrollment.status.in_(PAID_ENROLLMENT))})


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
    """Pairs for one day: circle method, turned `turn` steps. Odd count: the one left over joins the last pair."""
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


def day_turn(batch, ls):
    """How many partner-call days came before this one (so each day turns the circle once)."""
    from .week_plan import load, slot_day, SAT_FIRST
    plan = load(batch.program)
    day = slot_day(batch.start_date, ls.week_no, ls.weekday)
    days = [d for d in plan.get("partner_days", []) if d in SAT_FIRST]
    turn = 0
    for w in range(1, ls.week_no + 1):
        for d in sorted(days, key=SAT_FIRST.index):
            if slot_day(batch.start_date, w, d) < day:
                turn += 1
    return turn


def pairs_for(ls, batch, create=True):
    """The day's pairs for this partner-call lesson (made once, then kept). A student whose seat was confirmed after
    the pairs were made is added to them, so she can do the day's call too."""
    from ..models import PartnerPair
    rows = PartnerPair.query.filter_by(lesson_id=ls.id, batch_id=batch.id).order_by(PartnerPair.id).all()
    if not create:
        return rows
    if rows:
        return rows if ls.is_closed() else _add_newcomers(rows, ls, batch)
    for group in round_robin(batch_students(batch), day_turn(batch, ls)):
        if len(group) < 2:
            continue
        row = PartnerPair(lesson_id=ls.id, batch_id=batch.id, user_ids=",".join(map(str, group)))
        db.session.add(row)
        rows.append(row)
    db.session.flush()
    return rows


def _add_newcomers(rows, ls, batch):
    """Students of the batch who are in no pair yet: two and two together, a single one joins the smallest pair."""
    from ..models import PartnerPair
    paired = {i for p in rows for i in p.ids()}
    new = [i for i in batch_students(batch) if i not in paired]
    while len(new) > 1:
        row = PartnerPair(lesson_id=ls.id, batch_id=batch.id, user_ids=f"{new.pop(0)},{new.pop(0)}")
        db.session.add(row)
        rows.append(row)
    if new:         # (a pair everyone moved away from is empty: partner_away.py)
        pair = min([p for p in rows if p.ids()] or rows, key=lambda p: len(p.ids()))
        pair.user_ids = ",".join(map(str, pair.ids() + [new[0]]))
        if pair.room is not None:
            pair.room.capacity = len(pair.ids())
    db.session.flush()
    return rows


def my_pair(user_id, ls, batch):
    return next((p for p in pairs_for(ls, batch) if user_id in p.ids()), None)


def call_minutes(size, need):
    """The longest a call of this many students lasts. `need` = the minutes that complete the task: whoever joins a
    running call always has that long left, also when the trainer asks for long calls."""
    return max(CALL_MINUTES, need + 5) + max(EXTRA_MINUTES, need) * max(size - 2, 0)


def pair_minutes(pair):
    from .week_plan import load
    return call_minutes(len(pair.ids()), load(pair.lesson.module.program).get("partner_minutes") or 10)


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


def pair_room(pair, host_id):
    """The pair's private voice room (made when one of them first opens it)."""
    from ..models import PracticeRoom
    if pair.room is not None and pair.room.ends_at and pair.room.ends_at <= utcnow():
        pair.room.ends_at = pair.room.duration_minutes = None      # a new try: call_over() was asked first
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
    """Swap two students between their pairs (the trainer). Returns True when done."""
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
    return True


def room_allows(room, user):
    """Private course rooms: only the pair / only the batch (the team always)."""
    if not room.kind:
        return True
    if user.is_staff or user.has_role("trainer"):
        return True
    from ..models import PartnerPair, Enrollment, PAID_ENROLLMENT
    if room.kind == "pair":
        pair = PartnerPair.query.filter_by(room_id=room.id).first()
        return bool(pair and user.id in pair.ids())
    if room.kind == "live":
        return Enrollment.query.filter(Enrollment.batch_id == room.batch_id, Enrollment.user_id == user.id,
                                       Enrollment.status.in_(PAID_ENROLLMENT)).first() is not None
    return False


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
    """{"pair", "partners" (users), "room", "seconds", "need"}; completes the task once she talked long enough."""
    from .week_plan import load
    from ..models import User
    plan = plan or load(batch.program)
    need = (plan.get("partner_minutes") or 10) * 60
    pair = my_pair(user_id, ls, batch)
    secs = day_seconds(user_id, ls.id, batch.id) if pair else 0
    done = False
    if pair and secs >= need and not ls.is_closed():
        done = complete(user_id, ls)
    partners = [db.session.get(User, i) for i in pair.ids() if i != user_id] if pair else []
    return {"pair": pair, "partners": [u for u in partners if u], "seconds": secs, "need": need, "just_done": done}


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
