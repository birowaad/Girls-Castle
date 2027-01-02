"""Her journey in the castle: real practice time, badges with progress, member titles (ranks) and gentle motivation.

Everything here is computed on the server. A member sees her own detailed time; other members only see her
title and her badges.

To rename a title, change its text in translations/ar.json and en.json ("rank.<code>"); to move the thresholds,
edit RANKS below. The codes are stored on each profile, so keep them stable.
"""
from datetime import datetime, timedelta

from sqlalchemy import func

from .extensions import db
from .models.base import utcnow

# ---------------------------------------------------------------- voice-room time
# Her time in a session runs from her first entry to the last moment she was in it (Abeer, 2026-12-26):
#   - being connected with at least one other member counts;
#   - a short absence (she left and came back, the network froze, her partner dropped out for a moment) counts too, once
#     she is back, when it is not longer than ABSENCE_MAX. A longer one is not counted, and nobody counts after her last
#     moment in the call;
#   - "present most of the time": the absences counted are never more than the time she was really connected, so opening
#     the room for a moment now and then does not collect minutes;
#   - time already counted in another room (a breakout room, a second tab) is never counted again.
# One VoiceSession row = one visit with its short absences. Coming back after a longer absence opens another row, and
# every total adds the rows up.
BEAT_MAX_GAP = 30          # seconds; heartbeats this close together = connected without a break
ABSENCE_MAX = 10 * 60       # seconds; the longest absence that is still part of her visit
MUTED_IDLE_LIMIT = 30 * 60  # muted without a break for longer than this: an idle tab, stop counting until she unmutes
SESSION_MAX = 4 * 3600      # one visit never counts for more than 4 hours
SITTING_HOURS = 6           # visits to the same room this recent are shown to her together, as one session


def voice_open(user_id, room_id, sid):
    """She joined the voice call: carry on with her visit if she was here a few minutes ago, else start a new row."""
    from .models import VoiceSession
    now = utcnow()
    row = (VoiceSession.query.filter_by(user_id=user_id, room_id=room_id)
           .order_by(VoiceSession.started_at.desc(), VoiceSession.id.desc()).first())
    if row is not None and (now - (row.counted_to or row.last_beat)).total_seconds() <= ABSENCE_MAX:
        row.sid, row.last_beat, row.muted_since = sid, now, None
        return
    db.session.add(VoiceSession(user_id=user_id, room_id=room_id, sid=sid, started_at=now, last_beat=now))


def voice_beat(user_id, room_id, sid, muted, others):
    """Heartbeat from her browser (rules above). Returns her seconds in this session so far (shown live in the room)."""
    from .models import VoiceSession
    row = VoiceSession.query.filter_by(user_id=user_id, room_id=room_id, sid=sid).first()
    if row is None:
        return 0
    now = utcnow()
    if muted:
        row.muted_since = row.muted_since or row.last_beat
    else:
        row.muted_since = None
    idle = row.muted_since is not None and (now - row.muted_since).total_seconds() > MUTED_IDLE_LIMIT
    if others and not idle:
        _count(row, now)
    row.last_beat = now
    return voice_added(user_id, room_id, now=now)


def _count(row, now):
    """Add the time since the last counted moment to her visit."""
    from .models import VoiceSession
    since = row.counted_to or row.last_beat
    elsewhere = (db.session.query(func.max(VoiceSession.counted_to))
                 .filter(VoiceSession.user_id == row.user_id, VoiceSession.id != row.id,
                         VoiceSession.counted_to > since).scalar())
    gap = int(round((now - (elsewhere or since)).total_seconds()))
    connected = (row.seconds or 0) - (row.bridged_seconds or 0)
    away = row.away_seconds or 0
    if 0 < gap <= BEAT_MAX_GAP:
        connected += gap
    elif BEAT_MAX_GAP < gap <= ABSENCE_MAX and row.counted_to:
        away += gap
    connected = min(connected, SESSION_MAX)
    row.away_seconds = away
    row.bridged_seconds = min(away, connected, SESSION_MAX - connected)
    row.seconds = connected + row.bridged_seconds
    row.counted_to = now


def voice_added(user_id, room_id, now=None):
    """Seconds counted for her in one session: all her visits to this room in the last hours, not only the latest."""
    from .models import VoiceSession
    return int(db.session.query(func.coalesce(func.sum(VoiceSession.seconds), 0)).filter(
        VoiceSession.user_id == user_id, VoiceSession.room_id == room_id,
        VoiceSession.last_beat >= (now or utcnow()) - timedelta(hours=SITTING_HOURS)).scalar() or 0)


# ---------------------------------------------------------------- practice time
def _utc_midnight(day):
    """00:00 of a platform day (Riyadh), as UTC."""
    from .courses.tasks import LOCAL_OFFSET
    return datetime(day.year, day.month, day.day) - LOCAL_OFFSET


def week_start(now=None):
    """Saturday 00:00 of this week in the platform's day, as UTC: the same week on her page, in the rankings, in the
    castle's goal and on the weekly chart."""
    from .courses.tasks import local_day
    day = local_day(now or utcnow())
    return _utc_midnight(day - timedelta(days=(day.weekday() - 5) % 7))


def month_start(now=None, back=0):
    """The 1st of this month (back=1: of the month before) 00:00 in the platform's day, as UTC."""
    from .courses.tasks import local_day
    day = local_day(now or utcnow()).replace(day=1)
    for _ in range(back):
        day = (day - timedelta(days=1)).replace(day=1)
    return _utc_midnight(day)


def _ended(start, minutes, now):
    return start + timedelta(minutes=minutes) <= now


def live_lessons(now, user_id=None, batch_id=None, since=None):
    """[(user_id, session, minutes)]: the live lessons that have ended and where she was marked present or late.

    A lesson held outside the castle (Google Meet) gives its full length. A weekly-plan lesson held in the castle's own
    room is already measured there as voice time, so it adds nothing here: the same hour is never counted twice. Only
    when the room measured less than what counts as being present (her call failed, and the trainer marked her) is the
    lesson completed to its full length."""
    from .courses.partners import LIVE_OPEN_BEFORE, LIVE_PRESENT_MINUTES
    from .models import Attendance, Lesson, PracticeRoom, Session, VoiceSession
    from .services import PRESENT
    q = (db.session.query(Attendance.user_id, Session).join(Session, Session.id == Attendance.session_id)
         .filter(Attendance.status.in_(PRESENT), Session.starts_at <= now))
    if user_id is not None:
        q = q.filter(Attendance.user_id == user_id)
    if batch_id is not None:
        q = q.filter(Session.batch_id == batch_id)
    if since is not None:
        q = q.filter(Session.starts_at >= since)
    rows = [(uid, s, s.duration_minutes or 60) for uid, s in q if _ended(s.starts_at, s.duration_minutes or 60, now)]
    sessions = {s.id: s for _, s, _ in rows}
    planned = {i for i, in db.session.query(Lesson.session_id).filter(Lesson.slot == "live",
                                                                       Lesson.session_id.in_(list(sessions) or [0]))}
    voice = {}
    if planned:
        main = db.aliased(PracticeRoom)         # the live room itself, or the one a small room was opened from
        v = (db.session.query(VoiceSession.user_id, main.batch_id, VoiceSession.started_at, VoiceSession.seconds)
             .join(PracticeRoom, PracticeRoom.id == VoiceSession.room_id)
             .join(main, main.id == func.coalesce(PracticeRoom.parent_id, PracticeRoom.id))
             .filter(main.kind == "live", main.batch_id.in_({sessions[i].batch_id for i in planned}), VoiceSession.seconds > 0))
        if user_id is not None:
            v = v.filter(VoiceSession.user_id == user_id)
        for uid, batch, at, secs in v:
            voice.setdefault((uid, batch), []).append((at, secs))
    out = []
    for uid, s, length in rows:
        if s.id in planned:
            first, last = s.starts_at - LIVE_OPEN_BEFORE, s.starts_at + timedelta(minutes=length + 30)
            measured = sum(secs for at, secs in voice.get((uid, s.batch_id), ()) if first <= at <= last) / 60
            length = 0 if measured >= min(LIVE_PRESENT_MINUTES, max(1, length // 2)) else length - measured
        if length > 0:
            out.append((uid, s, length))
    return out


def _outside_events(user_id, now):
    """Events she joined or hosted that were held outside a castle voice room and have ended.
    (Events in a castle room are counted by the measured voice time instead.)"""
    from .models import Event, EventRSVP
    joined = (Event.query.join(EventRSVP, EventRSVP.event_id == Event.id)
              .filter(EventRSVP.user_id == user_id, Event.starts_at <= now, Event.room_id.is_(None)).all())
    hosted = Event.query.filter(Event.created_by_id == user_id, Event.starts_at <= now, Event.room_id.is_(None)).all()
    return [e for e in {e.id: e for e in joined + hosted}.values() if _ended(e.starts_at, e.duration_minutes or 45, now)]


def fmt_hm(minutes, lang="ar"):
    """'1 س 25 د' / '1 h 25 min'."""
    minutes = int(minutes or 0)
    h, m = divmod(minutes, 60)
    ar = lang == "ar"
    if not h:
        return f"{m} د" if ar else f"{m} min"
    return (f"{h} س {m} د" if ar else f"{h} h {m} min") if m else (f"{h} س" if ar else f"{h} h")


MINUTE_KINDS = ("lesson", "event", "club", "room", "challenge", "study")


def _kind_items(user_id, now):
    """(start, minutes, kind) for everything that adds to her practice time. kind is one of MINUTE_KINDS: lesson (live
    course session), event, club (Book Club discussion), room (practice with other members), challenge, study."""
    from .models import Event, PracticeRoom, VoiceSession
    # A live lesson or an outside event is added once it has ended (its full length; attendance comes from the trainer).
    items = [(s.starts_at, m, "lesson") for _, s, m in live_lessons(now, user_id=user_id)]
    for e in _outside_events(user_id, now):
        items.append((e.starts_at, e.duration_minutes or 45, "club" if e.book_id else "event"))
    voice = (db.session.query(VoiceSession.started_at, VoiceSession.seconds, VoiceSession.room_id)
             .filter(VoiceSession.user_id == user_id, VoiceSession.seconds > 0).all())
    room_kind = {room_id: "club" if book_id else "event" for room_id, book_id in
                 db.session.query(Event.room_id, Event.book_id)
                 .filter(Event.room_id.in_({v.room_id for v in voice} or [0]))}
    room_kind.update((r, "lesson") for r, in db.session.query(PracticeRoom.id).filter(      # a live lesson in the castle
        PracticeRoom.kind == "live", PracticeRoom.id.in_({v.room_id for v in voice} or [0])))
    for started, seconds, room_id in voice:
        items.append((started, seconds / 60, room_kind.get(room_id, "room")))
    # Tower 2: every weekly / monthly challenge she finished adds its practice minutes (on the day she sent it in)
    for e in finished_challenges(user_id):
        items.append((e.done_at, e.practice_minutes(), "challenge"))
    # Tower 2 self-study: the minutes the timer credited (app/study.py)
    from .study import timed_items as study_items
    items.extend((s, m, "study") for s, m in study_items(user_id))
    return items


def _timed_items(user_id, now):
    """(start, minutes) for everything that adds to her practice time."""
    return [(s, m) for s, m, _ in _kind_items(user_id, now)]


def minutes_by_kind(user):
    """Her total practice minutes split by kind: [(kind, minutes)], in MINUTE_KINDS order, without empty kinds.
    The profile shows these totals instead of a list of session names. They add up to practice_time()["total"]."""
    raw = dict.fromkeys(MINUTE_KINDS, 0)
    for _, m, kind in _kind_items(user.id, utcnow()):
        raw[kind] += m
    out = {k: int(m) for k, m in raw.items()}
    # whole minutes lost to rounding go to the kinds with the largest fractions
    left = int(sum(raw.values())) - sum(out.values())
    for k in sorted(raw, key=lambda k: raw[k] - out[k], reverse=True)[:left]:
        out[k] += 1
    return [(k, m) for k, m in out.items() if m]


def finished_challenges(user_id):
    """Her finished challenges (task sent in, or reviewed by the trainer), newest first."""
    from .models import ChallengeEntry
    return (ChallengeEntry.query.filter(ChallengeEntry.user_id == user_id,
                                        ChallengeEntry.status.in_(("done", "reviewed")),
                                        ChallengeEntry.done_at.isnot(None))
            .order_by(ChallengeEntry.done_at.desc()).all())


def practice_time(user):
    """Minutes this week, this month and in total, and the weekly goal."""
    now = utcnow()
    ws, ms = week_start(now), month_start(now)
    items = _timed_items(user.id, now)
    week = sum(m for s, m in items if s >= ws)
    month = sum(m for s, m in items if s >= ms)
    total = sum(m for s, m in items)
    goal = (user.profile.weekly_goal_minutes if user.profile else 60) or 60
    # streak: weeks in a row with the goal reached (this week counts once it is reached)
    by_week = {}
    for s, m in items:
        k = week_start(s)
        by_week[k] = by_week.get(k, 0) + m
    streak, k = 0, ws
    if by_week.get(k, 0) < goal:
        k -= timedelta(days=7)
    while by_week.get(k, 0) >= goal:
        streak += 1
        k -= timedelta(days=7)
    from .models import VoiceSession
    voice = (db.session.query(func.coalesce(func.sum(VoiceSession.seconds), 0))
             .filter(VoiceSession.user_id == user.id).scalar() or 0) / 60
    return {"week": int(week), "month": int(month), "total": int(total), "voice": int(voice),
            "goal": goal, "goal_pct": min(100, round(week / goal * 100)) if goal else 0,
            "goal_left": max(0, int(goal - week)), "streak": streak}


# ---------------------------------------------------------------- badges
# code -> (metric, target). Badges without a target are given by a person (speaking_confidence: trainer feedback;
# founding_member: the launch offer).
BADGE_RULES = {
    "first_session": ("attended", 1),
    "active_participant": ("attended", 5),
    "consistency_champion": ("attended", 10),
    "discussion_contributor": ("talk", 5),
    "learning_milestone": ("activities", 10),
    "speaking_hour_1": ("minutes", 60),
    "speaking_hours_10": ("minutes", 600),
    "speaking_hours_50": ("minutes", 3000),
    "complete_profile": ("profile", 8),        # every item in PROFILE_ITEMS
    "challenge_champion": ("challenges", 3),   # weekly / monthly learning-center challenges finished
}
BADGE_ORDER = ["founding_member", "complete_profile", "first_session", "speaking_hour_1", "active_participant", "speaking_hours_10",
               "consistency_champion", "speaking_hours_50", "discussion_contributor", "learning_milestone",
               "challenge_champion", "speaking_confidence"]


PROFILE_ITEMS = ("avatar", "bio", "country", "city", "occupation", "goals", "telegram", "placement")


def profile_items(user):
    """Which parts of her profile are filled in: {item: bool}. All of them earn the "distinguished profile" badge."""
    from .models import PlacementAttempt
    pr = user.profile
    if pr is None:
        return {k: False for k in PROFILE_ITEMS}
    return {"avatar": bool(pr.avatar), "bio": bool((pr.bio or "").strip()), "country": bool(pr.country),
            "city": bool(pr.city), "occupation": bool(pr.occupation), "goals": bool(pr.learning_goals),
            "telegram": bool(pr.telegram_username or pr.telegram_chat_id),
            "placement": PlacementAttempt.query.filter_by(user_id=user.id).first() is not None}


def _completed_lessons(user_id, task, late=False):
    """Course lessons she completed: tasks (she sent in her work) or the others (video / reading). late=True counts
    only the tasks she sent after their due date."""
    from .models import LessonProgress, Lesson
    q = (LessonProgress.query.join(Lesson, Lesson.id == LessonProgress.lesson_id)
         .filter(LessonProgress.user_id == user_id, LessonProgress.status == "completed"))
    if late:
        return q.filter(Lesson.kind == "task", LessonProgress.is_late.is_(True)).count()
    return q.filter(Lesson.kind == "task").count() if task else q.filter(Lesson.kind != "task").count()


def contribution(user):
    """The numbers that badges and titles are based on."""
    from .models import Attendance, CirclePost, Event, EventRSVP, Post, Comment, ProgressRecord, ChallengeEntry
    from .services import PRESENT
    now = utcnow()
    sessions = Attendance.query.filter(Attendance.user_id == user.id, Attendance.status.in_(PRESENT)).count()
    joined = {e.id for e in Event.query.join(EventRSVP, EventRSVP.event_id == Event.id)
              .filter(EventRSVP.user_id == user.id, Event.starts_at <= now)}
    joined |= {e.id for e in Event.query.filter(Event.created_by_id == user.id, Event.starts_at <= now,
                                             Event.tower_card_id.is_(None))}
    from .tower_challenge import attended_event_ids      # tower challenge sessions: only the ones she took part in
    joined |= attended_event_ids(user.id)
    # Tower 2 course sessions (a course event with a voice room) count only when she really took part (at least
    # tower2_courses.ATTEND_SECONDS of voice time), not for signing up
    course_rooms = {e.id for e in Event.query.filter(Event.id.in_(joined or [0]), Event.program_id.isnot(None),
                                                       Event.room_id.isnot(None))}
    if course_rooms:
        from .tower2_courses import attended_sessions
        joined -= course_rooms - {ev.id for ev, _, _ in attended_sessions(user.id)}
    posts = Post.query.filter_by(author_id=user.id).count()
    comments = Comment.query.filter_by(author_id=user.id).count()
    hall = CirclePost.query.filter(CirclePost.author_id == user.id, CirclePost.batch_id.is_(None),
                                   CirclePost.is_hidden.is_(False))          # the castle community
    posts += hall.filter(CirclePost.parent_id.is_(None)).count()
    comments += hall.filter(CirclePost.parent_id.isnot(None)).count()
    minutes = int(sum(m for _, m in _timed_items(user.id, now)))
    from .study import total_minutes as study_total
    days = max(0, (now - (user.created_at or now)).days)
    return {"profile": sum(profile_items(user).values()), "attended": sessions + len(joined), "sessions": sessions, "events": len(joined), "posts": posts,
            "comments": comments, "talk": posts + comments, "minutes": minutes, "days": days,
            "study_minutes": study_total(user.id),
            "activities": ProgressRecord.query.filter_by(user_id=user.id).count(),
            "lessons": _completed_lessons(user.id, task=False), "tasks": _completed_lessons(user.id, task=True),
            "late_tasks": _completed_lessons(user.id, task=True, late=True),
            "challenges": ChallengeEntry.query.filter(ChallengeEntry.user_id == user.id,
                                                      ChallengeEntry.status.in_(("done", "reviewed"))).count()}


def badge_progress(user, stats=None):
    """Every badge with how far she is: [{code, a, earned, have, need, pct}]."""
    from .models import Achievement, MemberAchievement
    stats = stats or contribution(user)
    owned = {ma.achievement.code: ma for ma in MemberAchievement.query.filter_by(user_id=user.id)}
    all_ach = {a.code: a for a in Achievement.query.all()}
    out = []
    for code in BADGE_ORDER + sorted(c for c in all_ach if c not in BADGE_ORDER):
        a = all_ach.get(code)
        if not a:
            continue
        if code == "founding_member" and not owned.get(code):
            from .founding import is_open
            if not is_open():
                continue      # the launch offer is over: nothing left to earn here
        rule = BADGE_RULES.get(code)
        have = min(stats[rule[0]], rule[1]) if rule else None
        out.append({"code": code, "a": a, "earned": owned.get(code), "metric": rule[0] if rule else None,
                    "have": have, "need": rule[1] if rule else None,
                    "pct": 100 if owned.get(code) else (round(have / rule[1] * 100) if rule else 0)})
    return out


def next_badge(badges):
    """The not-yet-earned badge she is closest to (for the 'almost there' message)."""
    open_ = [b for b in badges if not b["earned"] and b["need"]]
    return max(open_, key=lambda b: b["pct"], default=None)


def award_badges(user, stats=None):
    """Give every rule-based badge she has reached. Returns the new codes."""
    from .models import Achievement, MemberAchievement
    from .services import notify
    stats = stats or contribution(user)
    owned = {ma.achievement.code for ma in MemberAchievement.query.filter_by(user_id=user.id)}
    new = []
    for code, (metric, need) in BADGE_RULES.items():
        if code in owned or stats[metric] < need:
            continue
        ach = Achievement.query.filter_by(code=code).first()
        if ach:
            db.session.add(MemberAchievement(user_id=user.id, achievement_id=ach.id))
            notify(user.id, "notif.achievement", f"/my-castle/members/{user.id}/achievements?b={code}",
                   name=ach.name_en, name_ar=ach.name_ar)
            new.append(code)
            from .honor import celebrate, CELEBRATED_BADGES
            if code in CELEBRATED_BADGES:
                celebrate(user, "badge", code)
    return new


# ---------------------------------------------------------------- member titles
# (code, minimum points, minimum days since joining). Names live in the translation files as "rank.<code>".
RANKS = [
    ("newcomer", 0, 0),        # قادمة جديدة
    ("resident", 20, 7),       # ساكنة القلعة
    ("voice", 60, 21),         # صوت القلعة
    ("knight", 150, 45),       # فارسة الكلمة
    ("princess", 300, 90),     # أميرة القلعة
    ("queen", 600, 180),       # ملكة القلعة
]
RANK_CODES = [r[0] for r in RANKS]


def points(stats):
    """Castle points earned: 5 per live session or event, 1 per 10 practice minutes, 2 per post, 1 per comment,
    per completed course lesson / course task / finished challenge the values the admin set (default 2 / 3 / 3,
    see app/points.py), 1 per other learning activity, and 1 per week of membership (up to a year).
    Spent points (placement retake) are taken off her balance in app/points.py, not here: titles use what she earned."""
    from .points import setting
    lessons, tasks = stats.get("lessons", 0), stats.get("tasks", 0)
    late = min(tasks, stats.get("late_tasks", 0))   # tasks sent after their due date earn the smaller value
    # every completed lesson / task also wrote one "activity" record: count it once, at the lesson / task value
    other = max(0, stats["activities"] - lessons - tasks)
    # Tower 2 self-study minutes count in her hours but earn no points (the lesson itself does, see app/study.py)
    practice = max(0, stats["minutes"] - stats.get("study_minutes", 0))
    return (5 * stats["attended"] + practice // 10 + 2 * stats["posts"] + stats["comments"]
            + other + setting("points_lesson") * lessons + setting("points_task") * (tasks - late)
            + setting("points_task_late") * late
            + setting("points_challenge") * stats.get("challenges", 0) + min(stats["days"] // 7, 52))


def rank_for(stats):
    pts = points(stats)
    best = RANKS[0]
    for r in RANKS:
        if pts >= r[1] and stats["days"] >= r[2]:
            best = r
    i = RANKS.index(best)
    nxt = RANKS[i + 1] if i + 1 < len(RANKS) else None
    return {"code": best[0], "points": pts, "next": nxt[0] if nxt else None,
            "next_points": nxt[1] if nxt else None, "next_days": nxt[2] if nxt else None,
            "pct": min(100, round(pts / nxt[1] * 100)) if nxt else 100}


def shows_rank(user):
    """Titles are for members (trainers and admins show their role instead)."""
    return user.profile is not None and user.has_role("member")


def update_rank(user, stats=None):
    """Store her current title; tell her when she moves up. Titles never go down."""
    if not shows_rank(user):
        return None
    from .services import notify
    stats = stats or contribution(user)
    r = rank_for(stats)
    old = user.profile.rank
    old_i = RANK_CODES.index(old) if old in RANK_CODES else -1
    new_i = RANK_CODES.index(r["code"])
    if new_i > old_i:
        user.profile.rank = r["code"]
        if old_i >= 0:   # no message for the very first title
            from .i18n import translate
            notify(user.id, "notif.rank_up", f"/my-castle/members/{user.id}",
                   name=translate(f"rank.{r['code']}", "en"), name_ar=translate(f"rank.{r['code']}", "ar"))
            from .honor import celebrate, CELEBRATED_RANKS
            if r["code"] in CELEBRATED_RANKS:
                celebrate(user, "rank", r["code"])
    return user.profile.rank


def refresh(user):
    """Award badges and update the title in one go (called when she opens her dashboard or profile)."""
    stats = contribution(user)
    award_badges(user, stats)
    update_rank(user, stats)
    if shows_rank(user):
        from .honor import check_streak
        check_streak(user, practice_time(user)["streak"])
    return stats
