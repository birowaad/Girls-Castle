"""The fixed weekly schedule of Tower 2 (Way to Speak) challenges.

Abeer's schedule (2026-12-19): every week (Sunday to Saturday) one grammar lesson with a specialist trainer,
two pronunciation days and two shadowing days (each day = one challenge with its live session). The admin
can change the days, times, lengths and trainers at /admin/challenges; they are kept in site_settings, so no
deploy is needed.

From the schedule, the drafts of this week and next week are created automatically (about hourly, by the
background loop) and on the admin's click. Drafts stay hidden from members until the admin adds the video
links and presses "Publish & announce".
"""
from datetime import date, timedelta

from flask import has_app_context

from .extensions import db

MAX_SLOTS = 7
SLOT_SKILLS = ("pronunciation", "shadowing", "grammar", "vocabulary")
# day = days after Sunday (0 = Sunday ... 6 = Saturday); time = Makkah time (UTC+3)
DEFAULT_SLOTS = [
    dict(skill="pronunciation", day=0, time="20:00", minutes=30, trainer_id=None),
    dict(skill="shadowing", day=1, time="20:00", minutes=30, trainer_id=None),
    dict(skill="grammar", day=2, time="20:00", minutes=45, trainer_id=None),
    dict(skill="pronunciation", day=3, time="20:00", minutes=30, trainer_id=None),
    dict(skill="shadowing", day=4, time="20:00", minutes=30, trainer_id=None),
]
AUTO_WEEKS = 2                  # this week + next week are kept ready as drafts
SCHEDULE_OFFSET = 180           # schedule times are Makkah time
DAYS_AR = ["الأحد", "الاثنين", "الثلاثاء", "الأربعاء", "الخميس", "الجمعة", "السبت"]
DAYS_EN = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"]
SKILL_ORDER = {"pronunciation": 0, "shadowing": 1, "grammar": 2, "vocabulary": 3}


def week_start(d):
    """The Sunday that starts d's week (the Castle's week runs Sunday to Saturday)."""
    return d - timedelta(days=(d.weekday() + 1) % 7)


def _clean_time(value):
    try:
        h, m = (int(x) for x in (value or "").split(":"))
    except ValueError:
        return None
    return f"{h:02d}:{m:02d}" if 0 <= h < 24 and 0 <= m < 60 else None


def _parse(raw):
    try:
        skill, day, hhmm, minutes, trainer = raw.split("|")
        slot = dict(skill=skill, day=int(day), time=_clean_time(hhmm), minutes=int(minutes),
                    trainer_id=int(trainer) if trainer else None)
    except (ValueError, AttributeError):
        return None
    if slot["skill"] not in SLOT_SKILLS or not 0 <= slot["day"] <= 6 or not slot["time"]:
        return None
    slot["minutes"] = min(max(slot["minutes"], 15), 120)
    return slot


def _rows():
    from .models import SiteSetting
    try:
        return {s.key: s.value for s in SiteSetting.query.filter(SiteSetting.key.like("ch_%"))}
    except Exception:      # table not created yet
        db.session.rollback()
        return {}


def load_slots():
    """The schedule, sorted by day then time. Before the admin saves one, Abeer's default schedule."""
    if not has_app_context():
        return [dict(s) for s in DEFAULT_SLOTS]
    rows = _rows()
    if "ch_slots" not in rows:
        return [dict(s) for s in DEFAULT_SLOTS]
    n = int(rows["ch_slots"]) if rows["ch_slots"].isdigit() else 0
    slots = [s for s in (_parse(rows.get(f"ch_slot_{i}")) for i in range(min(n, MAX_SLOTS))) if s]
    return sorted(slots, key=lambda s: (s["day"], s["time"]))


def auto_enabled():
    return _rows().get("ch_auto", "1") == "1"


def _put(key, value):
    from .models import SiteSetting
    row = db.session.get(SiteSetting, key)
    if row is None:
        db.session.add(SiteSetting(key=key, value=value))
    else:
        row.value = value


def save_slots(slots, auto=True):
    slots = slots[:MAX_SLOTS]
    for i, s in enumerate(slots):
        _put(f"ch_slot_{i}", f"{s['skill']}|{s['day']}|{s['time']}|{s['minutes']}|{s['trainer_id'] or ''}")
    _put("ch_slots", str(len(slots)))
    _put("ch_auto", "1" if auto else "0")


def week_challenges(sunday):
    """Weekly challenges that start inside this Sunday-Saturday week, in schedule order."""
    from .models import Challenge
    rows = (Challenge.query.filter(Challenge.period == "weekly", Challenge.starts_on >= sunday,
                                   Challenge.starts_on <= sunday + timedelta(days=6)).all())
    return sorted(rows, key=lambda c: (c.starts_on, SKILL_ORDER.get(c.skill, 9), c.id))


def slot_for(challenge, slots=None):
    """The schedule slot a challenge belongs to (same skill, same weekday), or None."""
    day = (challenge.starts_on.weekday() + 1) % 7
    for s in slots if slots is not None else load_slots():
        if s["skill"] == challenge.skill and s["day"] == day:
            return s
    return None


def _next_topic(skill, used, n):
    from .challenge_bank import BANK
    bank = BANK.get(skill) or BANK["pronunciation"]
    for item in bank:
        if item["title_en"] not in used:
            return item
    return bank[n % len(bank)]          # every topic used once: start the list again


def fill_week(sunday, created_by_id=None, slots=None):
    """Create the drafts of one week from the schedule. Safe to run again: a slot that already has its
    challenge (same skill, same day) is skipped. Returns how many drafts were added."""
    from .models import Challenge
    slots = load_slots() if slots is None else slots
    rows = week_challenges(sunday)
    taken = {(c.skill, c.starts_on) for c in rows}
    used = {t for (t,) in Challenge.query.with_entities(Challenge.title_en)}
    added = 0
    for i, s in enumerate(slots):
        day = sunday + timedelta(days=s["day"])
        if (s["skill"], day) in taken:
            continue
        topic = _next_topic(s["skill"], used, sunday.toordinal() // 7 + i)
        used.add(topic["title_en"])
        db.session.add(Challenge(created_by_id=created_by_id, period="weekly", starts_on=day,
                                 ends_on=sunday + timedelta(days=6), is_published=False,
                                 trainer_id=s["trainer_id"], minutes=s["minutes"], **topic))
        taken.add((s["skill"], day))
        added += 1
    return added


def ensure_upcoming(today=None, weeks=AUTO_WEEKS):
    """Keep this week's and next week's drafts ready (run by the background loop about hourly)."""
    if not auto_enabled():
        return 0
    first = week_start(today or date.today())
    n = sum(fill_week(first + timedelta(weeks=i)) for i in range(weeks))
    db.session.commit()
    return n


def sync_drafts(slots, today=None):
    """After the schedule changes: upcoming drafts take their slot's trainer and length, and automatic drafts
    left on a day that is no longer in the schedule are removed if nobody touched them (no video, no entries).
    Published challenges are never changed."""
    from .models import Challenge
    first = week_start(today or date.today())
    for c in Challenge.query.filter(Challenge.period == "weekly", Challenge.is_published.is_(False),
                                    Challenge.starts_on >= first).all():
        slot = slot_for(c, slots)
        if slot:
            c.trainer_id, c.minutes = slot["trainer_id"] or c.trainer_id, slot["minutes"]
        elif c.created_by_id is None and not c.video_url and not c.entries:
            db.session.delete(c)


def time_label(hhmm, ar=True):
    h, m = (int(x) for x in hhmm.split(":"))
    suffix = ("ص" if h < 12 else "م") if ar else ("am" if h < 12 else "pm")
    return f"{(h % 12) or 12}:{m:02d} {suffix}"
