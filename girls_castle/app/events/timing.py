"""Event times are stored in UTC. Members see them in their own time zone.

The browser reports its UTC offset in the `tzo` cookie (minutes east of UTC, set by app.js).
Until it does, times are shown in Riyadh time (UTC+3), which is also close to Sudan (UTC+2).
"""
from datetime import timedelta

from flask import request

DEFAULT_OFFSET = 180  # Asia/Riyadh
SUDAN_OFFSET = 120
TIMES_OF_DAY = ("morning", "afternoon", "evening")


def parse_offset(raw):
    try:
        val = int(raw)
    except (TypeError, ValueError):
        return None
    return val if -720 <= val <= 840 else None


def member_offset():
    off = parse_offset(request.cookies.get("tzo"))
    return DEFAULT_OFFSET if off is None else off


def to_local(dt, offset):
    return dt + timedelta(minutes=offset) if dt else dt


def ev_local(dt):
    """An event time (UTC) in the member's time zone, for templates outside the events pages."""
    return to_local(dt, member_offset())


def to_utc(local_dt, offset):
    return local_dt - timedelta(minutes=offset)


def clock(local_dt, lang):
    """12-hour clock: 6:30 PM / 6:30 م."""
    pm = local_dt.hour >= 12
    suffix = ("م" if pm else "ص") if lang == "ar" else ("PM" if pm else "AM")
    return f"{local_dt.hour % 12 or 12}:{local_dt.minute:02d} {suffix}"


def saved_offset(user):
    """Her zone for messages sent when she is not on the site: what her browser last reported, None if not known yet."""
    return user.profile.tz_offset if user and user.profile else None


def when_text(dt, lang, offset=None):
    """An event time (UTC) for messages. Sudan time always comes first (most members are there), then the time in
    her own zone when it differs, or Makkah time when her zone (`offset`) is not known."""
    from ..i18n import format_date
    ar = lang == "ar"
    sudan = to_local(dt, SUDAN_OFFSET)
    first = f"{clock(sudan, lang)} {'بتوقيت السودان' if ar else 'Sudan time'}"
    day, sep = format_date(sudan, lang=lang), "، " if ar else ", "
    if offset == SUDAN_OFFSET:
        return f"{day}{sep}{first}"
    if offset is None:
        other, name = to_local(dt, DEFAULT_OFFSET), "بتوقيت مكة" if ar else "Makkah time"
    else:
        other, name = to_local(dt, offset), "بتوقيتك" if ar else "your time"
    second = f"{clock(other, lang)} {name}"
    if other.date() != sudan.date():
        return f"{day} {first} ({format_date(other, lang=lang)} {second})"
    return f"{day}{sep}{first} ({second})"


def offset_label(offset):
    sign = "+" if offset >= 0 else "-"
    h, m = divmod(abs(offset), 60)
    return f"UTC{sign}{h}" + (f":{m:02d}" if m else "")


def time_of_day(local_dt):
    h = local_dt.hour
    if 5 <= h < 12:
        return "morning"
    if 12 <= h < 17:
        return "afternoon"
    return "evening"


def weekly_dates(first_local, days, until, limit=36):
    """Local start times for a weekly repeat: the first date, then every chosen weekday up to `until` (a date)."""
    out = [first_local]
    d = first_local + timedelta(days=1)
    while d.date() <= until and len(out) < limit:
        if d.weekday() in days:
            out.append(d)
        d += timedelta(days=1)
    return out
