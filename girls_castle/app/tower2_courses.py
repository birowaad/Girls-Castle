"""Tower 2 free courses (Way to Speak): Miss.Ibtihal's Phonetics and Shadowing courses inside the platform.

What a member gets
    Every member can open a Tower 2 course (Program.tower == 2) without a seat or payment. For each lesson she
    chooses: study it alone, or discuss it with classmates in a free 25-minute group session. Sessions come from a
    fixed weekly schedule (one EventTemplate per course and slot, made by the admin at /admin/tower2) or a member
    proposes one herself from the course or lesson page. Each session is an ordinary Event with its voice room, so
    the calendar, reminders, minutes and the light screen sharing (app/practice/screen.py) all work as usual.

One events system for every tower
    An event belongs to a tower through its course (Event.program_id -> Program.tower). Book Club discussions are
    Tower 3. Nothing else is tower-specific, so achievements are counted the same way everywhere.

Achievement log
    achievement_log(user) lists what she finished, newest first, each with the tower it came from: lessons and
    tasks (course tower), challenges (Tower 2, or Tower 1 for a course challenge), course practice sessions she
    really took part in (at least ATTEND_SECONDS of voice time), live course sessions (Tower 1) and Book Club
    discussions (Tower 3). The member profile shows it; candidates() ranks members for the admins who pick the
    distinguished ones (20% off a Tower 1 course, see app/contest.py).
"""
from datetime import datetime, timedelta

from .extensions import db
from .models.base import utcnow

FREE_TOWER = 2
SESSION_MINUTES = 25
SESSION_SEATS = 10
ATTEND_SECONDS = 5 * 60          # voice time in a course session that counts as having taken part
SCHEDULE_TIME = "21:00"          # Makkah time; the Tower 2 challenges use 20:00 on Sunday-Thursday
# Starter courses (slug -> names, summary, weekly days with Monday = 0). The admin can edit everything afterwards.
STARTERS = {
    "phonetics": dict(
        name_ar="كورس الصوتيات (Phonetics)", name_en="Phonetics course",
        summary_ar="تعرّفي على أصوات الإنجليزية ورموزها، وكيف تنطقين كل صوت بوضوح. مع مس ابتهال.",
        summary_en="Learn the sounds of English and their symbols, and how to say each one clearly. With Miss.Ibtihal.",
        days="6,1"),          # Sunday and Tuesday
    "shadowing": dict(
        name_ar="كورس الشادوينق (Shadowing)", name_en="Shadowing course",
        summary_ar="استمعي للجملة ثم كرّريها مباشرة بنفس السرعة والتنغيم، يومًا بعد يوم. مع مس ابتهال.",
        summary_en="Listen to a sentence, then repeat it straight away at the same speed and rhythm. With Miss.Ibtihal.",
        days="0,2"),          # Monday and Wednesday
}


# ------------------------------------------------------------------ courses
def free_courses(published_only=True):
    from .models import Program
    q = Program.query.filter(Program.tower == FREE_TOWER)
    if published_only:
        q = q.filter(Program.is_published.is_(True))
    return q.order_by(Program.sort_order, Program.id).all()


def starter_course(slug):
    """The published Tower 2 course with this slug (phonetics / shadowing), if it exists."""
    from .models import Program
    return Program.query.filter_by(slug=slug, tower=FREE_TOWER, is_published=True).first()


def ensure_starter_courses():
    """Create the Phonetics and Shadowing courses (empty, published) when missing. Returns how many were made."""
    from .models import Program, CourseModule, LEVELS
    n = 0
    for i, (slug, c) in enumerate(STARTERS.items()):
        if Program.query.filter_by(slug=slug).first():
            continue
        p = Program(slug=slug, name_ar=c["name_ar"], name_en=c["name_en"], summary_ar=c["summary_ar"],
                    summary_en=c["summary_en"], levels=",".join(LEVELS), duration_weeks=4, tower=FREE_TOWER,
                    is_published=True, sort_order=i)
        db.session.add(p)
        db.session.flush()
        db.session.add(CourseModule(program_id=p.id, title_ar="الوحدة الأولى", title_en="Unit 1", position=0))
        n += 1
    db.session.commit()
    return n


def course_cards(user):
    """Cards for the learning center: the free courses she started (progress, next session) first, then the other
    free courses with a "Start" button (app/my_courses.py). Each card says whether she joined it."""
    from .courses.routes import course_progress
    from .events.timing import member_offset, to_local
    from .study import course_minutes
    from .my_courses import joined_ids, sees_everything
    off = member_offset()
    studied = course_minutes(user.id)
    out = []
    mine = joined_ids(user)
    staff = sees_everything(user)
    # she may take several free courses together (e.g. Phonetics and Shadowing on alternate days): the ones she
    # started come first, each other free course keeps its "Start" button
    courses = sorted(free_courses(), key=lambda p: p.id not in mine)
    for p in courses:
        prog = course_progress(user.id, p)
        lessons = [ls for m in p.modules for ls in m.lessons if ls.is_released()]
        nxt = next((ls for ls in lessons if prog["status"].get(ls.id) != "completed"), None)
        sessions = upcoming_sessions(p, limit=1)
        s = sessions[0] if sessions else None
        out.append({"program": p, "p": prog, "next": nxt, "session": s, "lessons": len(lessons),
                    "study_minutes": studied.get(p.id, 0),
                    "joined": staff or p.id in mine,
                    "session_local": to_local(s.starts_at, off) if s else None})
    return out


# ------------------------------------------------------------------ sessions
def upcoming_sessions(program, lesson=None, limit=6, now=None):
    """Published course sessions that have not ended, soonest first. With a lesson: that lesson's sessions and
    the general ones of the course (no lesson set)."""
    from .models import Event
    now = now or utcnow()
    q = Event.query.filter(Event.program_id == program.id, Event.is_published.is_(True),
                           Event.starts_at >= now - timedelta(minutes=SESSION_MINUTES + 30))
    if lesson is not None:
        q = q.filter((Event.lesson_id == lesson.id) | (Event.lesson_id.is_(None)))
    rows = [e for e in q.order_by(Event.starts_at).limit(limit * 2) if e.ends_at >= now]
    return rows[:limit]


def create_session(user, program, starts_at, lesson=None, title=None):
    """A free 25-minute group session about a course (and lesson), with its voice room. starts_at is UTC."""
    from .models import Event, EventRSVP, PracticeRoom
    name = lesson.title_ar if lesson is not None else program.name_ar
    title = (title or f"نناقش معًا: {name}")[:160]
    room = PracticeRoom(title=title, capacity=SESSION_SEATS, host_id=user.id, duration_minutes=SESSION_MINUTES,
                        ends_at=starts_at + timedelta(minutes=SESSION_MINUTES + 30))
    db.session.add(room)
    db.session.flush()
    ev = Event(kind="practice", title=title, starts_at=starts_at, duration_minutes=SESSION_MINUTES,
               capacity=SESSION_SEATS, created_by_id=user.id, room_id=room.id, event_type="study",
               program_id=program.id, lesson_id=lesson.id if lesson is not None else None,
               description=(program.summary_ar or "")[:2000] or None)
    db.session.add(ev)
    db.session.flush()
    db.session.add(EventRSVP(event_id=ev.id, user_id=user.id))
    return ev


def schedule(program):
    from .models import EventTemplate
    return EventTemplate.query.filter_by(program_id=program.id).order_by(EventTemplate.id).all()


def ensure_schedule(host_id):
    """Give every free course without a weekly schedule its default slots (25 minutes, SCHEDULE_TIME, the starter
    days or Thursday). Returns how many templates were created; the admin edits them on the event templates page."""
    from .models import EventTemplate
    n = 0
    for p in free_courses():
        if schedule(p):
            continue
        days = STARTERS.get(p.slug, {}).get("days", "3")
        db.session.add(EventTemplate(
            title=f"جلسة تطبيق جماعية: {p.name_ar}"[:160], event_type="study", local_time=SCHEDULE_TIME, weekdays=days,
            duration_minutes=SESSION_MINUTES, capacity=SESSION_SEATS, host_id=host_id, is_active=True, program_id=p.id,
            description=f"جلسة مجانية مدتها {SESSION_MINUTES} دقيقة لتطبيق دروس {p.name_ar} مع زميلاتك. "
                        "نراجع آخر درس نُشر، ونتدرّب عليه بصوتنا، ويمكن لإحدانا مشاركة شاشتها بطريقة خفيفة على الشبكة."))
        n += 1
    db.session.commit()
    return n


# ------------------------------------------------------------------ towers and achievements
def program_tower(program):
    return (program.tower or 1) if program is not None else None


def event_tower(ev):
    """Tower an event belongs to: its course's tower, Book Club = 3, otherwise None (a castle-wide event)."""
    if ev.program_id and ev.program is not None:
        return program_tower(ev.program)
    if ev.book_id:
        return 3
    return None


def _voice_by_room(user_id, since=None):
    """{room_id: (seconds, first start)} of her real voice time."""
    from .models import VoiceSession
    q = VoiceSession.query.filter(VoiceSession.user_id == user_id, VoiceSession.seconds > 0,
                                  VoiceSession.room_id.isnot(None))
    if since is not None:
        q = q.filter(VoiceSession.started_at >= since)
    out = {}
    for r in q:
        s, w = out.get(r.room_id, (0, r.started_at))
        out[r.room_id] = (s + r.seconds, min(w, r.started_at))
    return out


def attended_sessions(user_id, since=None):
    """Course / Book Club sessions she really took part in: [(event, minutes, when)]."""
    from .models import Event
    voice = _voice_by_room(user_id, since)
    if not voice:
        return []
    out = []
    for ev in Event.query.filter(Event.room_id.in_(list(voice)),
                                 (Event.program_id.isnot(None)) | (Event.book_id.isnot(None))):
        secs, when = voice[ev.room_id]
        if secs >= ATTEND_SECONDS:
            out.append((ev, secs // 60, when))
    return out


def _lang():
    try:
        from .i18n import get_locale
        return get_locale()
    except Exception:
        return "ar"


def achievement_log(user, limit=30):
    """What she achieved, newest first: [{when, kind, title, course, tower, minutes}].
    kind: lesson | task | study (self-study timer) | challenge | session | live | club."""
    from .models import LessonProgress, Lesson, CourseModule, Program, Attendance, Session, Batch
    from .services import PRESENT
    from .journey import finished_challenges
    lang = _lang()
    rows = []
    q = (db.session.query(LessonProgress, Lesson, Program)
         .join(Lesson, Lesson.id == LessonProgress.lesson_id)
         .join(CourseModule, CourseModule.id == Lesson.module_id)
         .join(Program, Program.id == CourseModule.program_id)
         .filter(LessonProgress.user_id == user.id, LessonProgress.status == "completed",
                 LessonProgress.completed_at.isnot(None))
         .order_by(LessonProgress.completed_at.desc()).limit(limit))
    for lp, ls, p in q:
        rows.append({"when": lp.completed_at, "kind": "task" if ls.kind == "task" else "lesson",
                     "title": ls.t("title", lang), "course": p.t("name", lang), "tower": program_tower(p), "minutes": 0})
    for e in finished_challenges(user.id)[:limit]:
        c = e.challenge
        rows.append({"when": e.done_at, "kind": "challenge", "title": c.t("title", lang),
                     "course": c.program.t("name", lang) if c.program_id and c.program else None,
                     "tower": 1 if c.program_id else 2, "minutes": e.practice_minutes()})
    for ev, minutes, when in attended_sessions(user.id):
        rows.append({"when": when, "kind": "club" if ev.book_id and not ev.program_id else "session", "title": ev.title,
                     "course": ev.program.t("name", lang) if ev.program is not None else None,
                     "tower": event_tower(ev), "minutes": minutes})
    from .study import recent as study_recent
    for st in study_recent(user.id, limit):
        rows.append({"when": st.started_at, "kind": "study",
                     "title": st.lesson.t("title", lang) if st.lesson is not None else st.program.t("name", lang),
                     "course": st.program.t("name", lang) if st.program is not None else None,
                     "tower": program_tower(st.program) if st.program is not None else FREE_TOWER, "minutes": st.minutes})
    now = utcnow()
    for s, b, p in (db.session.query(Session, Batch, Program).join(Attendance, Attendance.session_id == Session.id)
                    .join(Batch, Batch.id == Session.batch_id).join(Program, Program.id == Batch.program_id)
                    .filter(Attendance.user_id == user.id, Attendance.status.in_(PRESENT), Session.starts_at <= now)
                    .order_by(Session.starts_at.desc()).limit(limit)):
        rows.append({"when": s.starts_at, "kind": "live", "title": s.title, "course": p.t("name", lang),
                     "tower": 1, "minutes": s.duration_minutes or 60})
    rows.sort(key=lambda r: r["when"], reverse=True)
    return rows[:limit]


def tower_totals(rows):
    """{tower: count} for the log's rows (None = castle-wide)."""
    out = {}
    for r in rows:
        out[r["tower"]] = out.get(r["tower"], 0) + 1
    return out


# ------------------------------------------------------------------ admin: distinguished members
def candidates(start, end, limit=50):
    """Members ranked by their Tower 2 work between start and end (UTC datetimes), for the admins who pick the
    distinguished ones. Score: weeks active first, then lessons + sessions + challenges."""
    from .models import LessonProgress, Lesson, CourseModule, Program, User, ChallengeEntry, Challenge, Event, VoiceSession
    from .journey import week_start
    acts = {}

    def add(uid, key, when, n=1):
        a = acts.setdefault(uid, {"lessons": 0, "sessions": 0, "challenges": 0, "minutes": 0, "weeks": set()})
        a[key] += n
        a["weeks"].add(week_start(when))

    for lp in (LessonProgress.query.join(Lesson, Lesson.id == LessonProgress.lesson_id)
               .join(CourseModule, CourseModule.id == Lesson.module_id)
               .join(Program, Program.id == CourseModule.program_id)
               .filter(Program.tower == FREE_TOWER, LessonProgress.status == "completed",
                       LessonProgress.completed_at >= start, LessonProgress.completed_at < end)):
        add(lp.user_id, "lessons", lp.completed_at)
    for e in (ChallengeEntry.query.join(Challenge, Challenge.id == ChallengeEntry.challenge_id)
              .filter(Challenge.program_id.is_(None), ChallengeEntry.status.in_(("done", "reviewed")),
                      ChallengeEntry.done_at >= start, ChallengeEntry.done_at < end)):
        add(e.user_id, "challenges", e.done_at)
    rooms = {ev.room_id: ev for ev in Event.query.join(Program, Program.id == Event.program_id)
             .filter(Program.tower == FREE_TOWER, Event.room_id.isnot(None))}
    if rooms:
        per = {}
        for v in VoiceSession.query.filter(VoiceSession.room_id.in_(list(rooms)), VoiceSession.seconds > 0,
                                           VoiceSession.started_at >= start, VoiceSession.started_at < end):
            k = (v.user_id, v.room_id)
            s, w = per.get(k, (0, v.started_at))
            per[k] = (s + v.seconds, min(w, v.started_at))
        for (uid, _room), (secs, when) in per.items():
            if secs >= ATTEND_SECONDS:
                add(uid, "sessions", when)
                acts[uid]["minutes"] += secs // 60
    users = {u.id: u for u in User.query.filter(User.id.in_(list(acts) or [0]), User.is_active_account.is_(True))}
    rows = []
    for uid, a in acts.items():
        u = users.get(uid)
        if not u or u.is_staff or u.has_role("trainer"):
            continue
        score = a["lessons"] * 2 + a["sessions"] * 3 + a["challenges"] * 3
        rows.append({"user": u, "weeks": len(a["weeks"]), "lessons": a["lessons"], "sessions": a["sessions"],
                     "challenges": a["challenges"], "minutes": a["minutes"], "score": score})
    rows.sort(key=lambda r: (-r["weeks"], -r["score"], r["user"].full_name or ""))
    return rows[:limit]


def local_to_utc(value, offset_minutes):
    """'2026-12-20T21:00' in her time zone -> UTC datetime, or None."""
    try:
        local = datetime.strptime(value or "", "%Y-%m-%dT%H:%M")
    except ValueError:
        return None
    return local - timedelta(minutes=offset_minutes)
