"""The free month: every new account opens with a month of full access, and it renews for committed members.

Abeer, 2026-12-29: "first month free, and it renews for committed members. The committed member is the one who joins
4 events and enters the practice rooms twice a week."

How it is stored: nothing of its own. A free month is the plan "free" (User.membership_plan) that is active until
membership_until; the month is the MONTH_DAYS days before that moment. An admin who activates "Free" by hand on the
Members page starts exactly the same month.

What counts (measured voice time, never a sign-up alone):
- an event: ATTEND_SECONDS (5 minutes) of voice time in the event's room or its breakout rooms. An event held outside
  the castle's rooms has no voice time, so there her booking counts once the event has ended.
- a practice-room visit: the same 5 minutes in an ordinary practice room. The same room counts once a week, however
  often she comes back to it. Event rooms, partner calls and live course sessions are not practice-room visits.
Voice time only runs while someone else is in the call (app/journey.py voice_beat), so an empty room does not count.

The month has WEEKS weeks of 7 days from the day it started (platform time). As soon as she has the events and every
week has its visits, the next month is added to the end of this one, so a committed member is never locked out while
she waits. Runs from the background loop (every ~10 minutes) and when she opens her own page.
"""
from datetime import datetime, timedelta

from flask import current_app, g

from .extensions import db
from .models.base import utcnow

PLAN = "free"
MONTH_DAYS = 30
WEEKS = 4
# what the admin can change at Admin > Members > Free month: key -> (default, smallest, largest)
NUMBERS = {"free_month_events": (4, 1, 30), "free_month_rooms": (2, 1, 14)}
UNTIL_KEY, RENEW_KEY = "free_month_until", "free_month_renew"


# ---------------------------------------------------------------- settings
def _saved():
    if "_free_month" not in g:
        from .models import SiteSetting
        try:
            g._free_month = {s.key: s.value for s in
                             SiteSetting.query.filter(SiteSetting.key.in_([*NUMBERS, UNTIL_KEY, RENEW_KEY]))}
        except Exception:      # table not created yet (before the migration runs)
            db.session.rollback()
            g._free_month = {}
    return g._free_month


def settings():
    """{events, rooms: what a committed member does; until: last sign-up day (date) or None; renew: on / off}."""
    saved = _saved()
    out = {}
    for key, (default, lo, hi) in NUMBERS.items():
        try:
            out[key.rsplit("_", 1)[1]] = max(lo, min(hi, int(saved.get(key, default))))
        except ValueError:
            out[key.rsplit("_", 1)[1]] = default
    raw = (saved.get(UNTIL_KEY) or current_app.config.get("FREE_MONTH_UNTIL") or "").strip()
    try:
        out["until"] = datetime.strptime(raw, "%Y-%m-%d").date()
    except ValueError:         # "off" or not a date
        out["until"] = None
    out["renew"] = saved.get(RENEW_KEY, "1") == "1"
    return out


def save_settings(events, rooms, until, renew):
    """until: a date, or None to stop giving new accounts the month. The caller commits."""
    from .models import SiteSetting
    values = {"free_month_events": events, "free_month_rooms": rooms,
              UNTIL_KEY: until.isoformat() if until else "off", RENEW_KEY: "1" if renew else "0"}
    for key, value in values.items():
        if key in NUMBERS:
            _, lo, hi = NUMBERS[key]
            value = max(lo, min(hi, int(value)))
        db.session.merge(SiteSetting(key=key, value=str(value)))
    g.pop("_free_month", None)


def rule_words(rule, lang=None):
    """The rule said properly: {"events": "4 فعاليات", "rooms": "مرتين"} / {"events": "4 events", "rooms": "twice"}."""
    from .i18n import get_locale
    e, r = rule["events"], rule["rooms"]
    if (lang or get_locale()) == "ar":
        return {"events": "فعالية واحدة" if e == 1 else "فعاليتين" if e == 2 else f"{e} فعاليات" if e <= 10 else f"{e} فعالية",
                "rooms": "مرة واحدة" if r == 1 else "مرتين" if r == 2 else f"{r} مرات" if r <= 10 else f"{r} مرة"}
    return {"events": "1 event" if e == 1 else f"{e} events", "rooms": "once" if r == 1 else "twice" if r == 2 else f"{r} times"}


def is_open(now=None):
    """New accounts get the month (until the end of the last day, platform time)."""
    from .courses.tasks import local_day
    until = settings()["until"]
    return bool(until and local_day(now or utcnow()) <= until)


# ---------------------------------------------------------------- her month
def start(user, now=None):
    """Open a new member's account: the free month while the offer runs, else the 7-day trial. The caller commits."""
    from .models import MEMBER
    from .services import notify
    now = now or utcnow()
    if user.has_role(MEMBER) and is_open(now):
        ar, en = rule_words(settings(), "ar"), rule_words(settings(), "en")
        user.membership_status, user.membership_plan = "active", PLAN
        user.membership_until = now + timedelta(days=MONTH_DAYS)
        notify(user.id, "notif.free_month", "/my-castle/", date=user.membership_until.strftime("%Y-%m-%d"),
               events=en["events"], events_ar=ar["events"], rooms=en["rooms"], rooms_ar=ar["rooms"])
    else:
        user.trial_ends_at = now + timedelta(days=user.TRIAL_DAYS)
        notify(user.id, "notif.trial_started", "/membership")


def has_month(user):
    return bool(user.membership_plan == PLAN and user.membership_status == "active" and user.membership_until)


def _attended(user_id, since, until):
    """(event ids, {practice room id: [when she reached the 5 minutes' visits began]}) inside the period."""
    from .models import Event, PracticeRoom, VoiceSession
    from .journey import _outside_events
    from .tower2_courses import ATTEND_SECONDS
    rows = (db.session.query(VoiceSession.started_at, VoiceSession.seconds, PracticeRoom.id, PracticeRoom.parent_id)
            .join(PracticeRoom, PracticeRoom.id == VoiceSession.room_id)
            .filter(VoiceSession.user_id == user_id, VoiceSession.seconds > 0,
                    VoiceSession.started_at >= since, VoiceSession.started_at < until).all())
    visits = {}
    for when, seconds, room_id, parent_id in rows:       # a breakout room is part of its main room
        visits.setdefault(parent_id or room_id, []).append((when, seconds))
    event_of = dict(db.session.query(Event.room_id, Event.id).filter(Event.room_id.in_(list(visits) or [0])).all())
    private = {i for i, in db.session.query(PracticeRoom.id).filter(PracticeRoom.id.in_(list(visits) or [0]),
                                                                    PracticeRoom.kind.isnot(None))}
    events = {event_of[r] for r, v in visits.items() if r in event_of and sum(s for _, s in v) >= ATTEND_SECONDS}
    events |= {e.id for e in _outside_events(user_id, utcnow()) if since <= e.starts_at < until}
    return events, {r: v for r, v in visits.items() if r not in event_of and r not in private}


def progress(user, now=None):
    """Where she stands in the free month that ends at membership_until, or None without one.
    state: "ahead" (this month is done, the next one is already hers) | "done" (everything finished, renewal is off)
         | "on" (still possible) | "missed" (a week ended without its visits, or the month is over)."""
    from .courses.tasks import LOCAL_OFFSET, local_day
    from .tower2_courses import ATTEND_SECONDS
    if not has_month(user):
        return None
    now, rule = now or utcnow(), settings()
    end = user.membership_until
    begin = end - timedelta(days=MONTH_DAYS)
    # weeks start at midnight, platform time, so the first one is the day she joined and the six days after it
    first = datetime.combine(local_day(begin), datetime.min.time()) - LOCAL_OFFSET
    events, rooms = _attended(user.id, begin, end)
    weeks = []
    for n in range(WEEKS):
        lo, hi = first + timedelta(days=7 * n), first + timedelta(days=7 * (n + 1))
        done = sum(1 for v in rooms.values() if sum(s for when, s in v if lo <= when < hi) >= ATTEND_SECONDS)
        ok = done >= rule["rooms"]
        weeks.append({"n": n + 1, "from": lo + LOCAL_OFFSET, "to": hi + LOCAL_OFFSET - timedelta(days=1), "done": done,
                      "ok": ok, "state": "done" if ok else "missed" if now >= hi else "now" if now >= lo else "ahead"})
    met = len(events) >= rule["events"] and all(w["ok"] for w in weeks)
    if now < begin:
        state = "ahead"
    elif met:
        state = "done"
    elif now >= end or any(w["state"] == "missed" for w in weeks):
        state = "missed"
    else:
        state = "on"
    return {"begin": begin, "end": end, "events": len(events), "need_events": rule["events"], "need_rooms": rule["rooms"],
            "weeks": weeks, "met": met, "state": state, "renew": rule["renew"], "left": max((end - now).days, 0)}


def renew(user, now=None):
    """Add the next month when she has finished this one's part. True when it was added."""
    from .models import User
    from .services import notify
    if not settings()["renew"]:
        return False
    p = progress(user, now)
    if p is None or p["state"] != "done":
        return False
    until = p["end"] + timedelta(days=MONTH_DAYS)
    # claimed in one statement: two server workers never add two months for the same one
    claimed = (User.query.filter(User.id == user.id, User.membership_until == p["end"], User.membership_plan == PLAN)
               .update({"membership_until": until}, synchronize_session=False))
    if claimed:
        notify(user.id, "notif.free_renewed", "/my-castle/", date=until.strftime("%Y-%m-%d"))
        current_app.logger.info("Free month renewed: user %s until %s", user.id, until.date())
    db.session.commit()
    db.session.refresh(user)
    return bool(claimed)


def run_renewals(now=None):
    """Renew everyone who has finished her part. The month may have just ended (the server was down): she still gets it."""
    from .models import User
    now = now or utcnow()
    if not settings()["renew"]:
        return 0
    users = User.query.filter(User.membership_plan == PLAN, User.membership_status == "active",
                              User.membership_until > now - timedelta(days=3),
                              User.membership_until <= now + timedelta(days=MONTH_DAYS),
                              User.is_active_account.is_(True)).all()
    return sum(1 for u in users if renew(u, now))


def overview(now=None):
    """The admin's table: every member whose free month is running or ended in the last month, soonest end first."""
    from .models import User
    now = now or utcnow()
    users = (User.query.filter(User.membership_plan == PLAN, User.membership_status == "active",
                               User.membership_until > now - timedelta(days=MONTH_DAYS))
             .order_by(User.membership_until, User.id).all())
    return [{"user": u, "over": u.membership_until <= now, **progress(u, now)} for u in users]
