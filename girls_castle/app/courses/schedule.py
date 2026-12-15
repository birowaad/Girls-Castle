"""Release a whole course automatically: the trainer uploads every lesson once, then the platform opens them
day by day, a set number of each kind per day (e.g. 1 video, 1 reading and 1 task), on the days she chooses.
Lessons keep their course order: a later lesson never opens before an earlier one."""
from datetime import datetime, timedelta

from ..models import LESSON_KINDS

DAY_CODES = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]   # Python weekday() order


def ordered_lessons(program):
    return [ls for m in sorted(program.modules, key=lambda m: (m.position, m.id))
            for ls in sorted(m.lessons, key=lambda l: (l.position, l.id))]


def plan_release(lessons, start_day, at_time, days, per_day, now):
    """Return [(lesson, release_datetime)] for the given lessons, in order.

    start_day: date · at_time: time · days: set of weekday numbers (0 = Monday) ·
    per_day: {kind: how many of that kind can open on one day}."""
    days = set(days) or set(range(7))
    quota = {k: max(1, min(10, int(per_day.get(k) or 1))) for k in LESSON_KINDS}
    day = start_day
    while day.weekday() not in days:
        day += timedelta(days=1)
    counts, out = {k: 0 for k in LESSON_KINDS}, []
    for ls in lessons:
        kind = ls.kind if ls.kind in quota else "video"
        if counts[kind] >= quota[kind]:
            day += timedelta(days=1)
            while day.weekday() not in days:
                day += timedelta(days=1)
            counts = {k: 0 for k in LESSON_KINDS}
        counts[kind] += 1
        out.append((ls, datetime.combine(day, at_time)))
    return out


def parse_bulk(text, limit=200):
    """One lesson per line:  kind | Arabic title | English title | video link (optional) | English text | Arabic text.
    Kind may be written in Arabic or English (فيديو/video, قراءة/reading, مهمة/task). Returns (rows, bad_line_numbers)."""
    alias = {"فيديو": "video", "video": "video", "قراءة": "reading", "reading": "reading", "مهمة": "task", "task": "task",
             "واجب": "task"}
    rows, bad = [], []
    for n, line in enumerate((text or "").splitlines(), start=1):
        if not line.strip():
            continue
        parts = [p.strip() for p in line.split("|")]
        kind = alias.get(parts[0].lower()) if parts else None
        if not kind or len(parts) < 3 or not parts[1] or not parts[2]:
            bad.append(n)
            continue
        url = parts[3] if len(parts) > 3 and parts[3] else None
        if url and not url.startswith("https://"):
            bad.append(n)
            continue
        rows.append({"kind": kind, "title_ar": parts[1][:200], "title_en": parts[2][:200], "video_url": url,
                     "body_en": parts[4] if len(parts) > 4 and parts[4] else None,
                     "body_ar": parts[5] if len(parts) > 5 and parts[5] else None})
        if len(rows) >= limit:
            break
    return rows, bad
