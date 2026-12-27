"""«تحدي برج يناير» and the monthly challenges after it: speaking sessions between students, by level (Abeer, 2026-12-27).

How it works
    One challenge is one card the team adds to members (Admin > Content > Tower challenge). Inside it are two tracks,
    A2-B1 and B1-B2 (models/tower_challenge.py TRACKS). Every session day has one topic card per track, taken from the
    ready bank (app/tower_challenge_bank.py) and edited by the team; the topics get harder week by week. The team can
    also add extra weekly cards for one track or for both.
    Publishing makes one Event with a voice room per session and track, so the reminders, the room, the practice
    minutes and the points are the ones every event has. The seat is what opens the room (events/exclusive.py), and no
    booking is needed (events/audience.py). These events are not listed on the events page: they live in the
    challenge's own page. All times are typed and kept as Sudan time.

Attendance
    A session counts for her from ATTEND_MINUTES of voice time (less when the session itself is short). Each one is a
    stone in the tower and earns the points of an event; having a seat without coming earns nothing.
"""
import html
from datetime import date, datetime, timedelta

from flask import url_for

from .events.timing import SUDAN_OFFSET, to_local, to_utc
from .extensions import db
from .models import (Event, PracticeRoom, TowerCard, TowerChallenge, TowerSeat, TRACKS, VoiceSession)
from .models.base import utcnow
from .tower_challenge_bank import ready_card

ATTEND_MINUTES = 15
MAX_WEEKS = 4
MAX_DAYS = 5            # session days a week
MINUTES = [20, 25, 30, 45]
ROOM_EARLY = timedelta(minutes=15)      # the room opens this long before, as for every event


# ---------------------------------------------------------------- dates
def sudan_today(now=None):
    return to_local(now or utcnow(), SUDAN_OFFSET).date()


def sessions(ch):
    """[(number, week, date)] of the challenge's sessions, in order. Week 1 starts on starts_on."""
    days = ch.weekday_list()
    out = []
    for i in range(ch.weeks * 7):
        d = ch.starts_on + timedelta(days=i)
        if d.weekday() in days:
            out.append((len(out) + 1, i // 7 + 1, d))
    return out


def ends_on(ch):
    rows = sessions(ch)
    return rows[-1][2] if rows else ch.starts_on


def session_start(ch, card, day):
    """When this card's session starts (UTC): its own time if the team moved it, else the challenge's day and time."""
    if card.starts_at:
        return card.starts_at
    hh, mm = (int(x) for x in ch.local_time.split(":"))
    return to_utc(datetime(day.year, day.month, day.day, hh, mm), SUDAN_OFFSET)


def first_start(today=None):
    """The date offered for a new challenge: 10 January 2027 (the plan for the first one), then the next Sunday."""
    today = today or sudan_today()
    if today < date(2027, 1, 10):
        return date(2027, 1, 10)
    return today + timedelta(days=(6 - today.weekday()) % 7 or 7)


# ---------------------------------------------------------------- cards and sessions
def ensure_cards(ch):
    """Make the cards that are missing for the challenge's sessions, filled from the bank. Cards that are there stay as
    the team left them, also when the challenge gets shorter and longer again."""
    have = {(c.track, c.number) for c in ch.cards if c.kind == "day"}
    for number, _, _ in sessions(ch):
        for track in TRACKS:
            if (track, number) not in have:
                ch.cards.append(TowerCard(kind="day", track=track, number=number, **ready_card(track, number)))
    db.session.flush()


def day_cards(ch, track=None):
    """{(track, number): card} for the sessions the challenge has now."""
    n = len(sessions(ch))
    return {(c.track, c.number): c for c in ch.cards
            if c.kind == "day" and c.number <= n and track in (None, c.track)}


def week_cards(ch, week, track=None):
    return [c for c in ch.cards if c.kind == "week" and c.number == week and (track is None or c.track in (None, track))]


def session_title(ch, card):
    return f"{ch.title_ar} · {card.t('title', 'ar') or card.number}"[:160]


def sync(ch, by_id):
    """Bring the challenge's coming sessions in line with it: make, move or remove them. Sessions that have started are
    never touched. Returns (how many changed date or length, stored files to free after the commit)."""
    from .events.edit import cancel, move, update_details
    now = utcnow()
    days = {n: d for n, _, d in sessions(ch)}
    moved, keys = 0, []
    for card in [c for c in ch.cards if c.kind == "day"]:
        ev = card.event
        if ev is not None and ev.starts_at <= now:
            continue
        day = days.get(card.number)
        start = session_start(ch, card, day) if day else None
        if not ch.is_published or start is None or start <= now:
            if ev is not None:
                keys += cancel(ev, tell=False)
            continue
        values = {"title": session_title(ch, card), "level": card.track, "capacity": ch.capacity}
        if ev is None:
            room = PracticeRoom(host_id=by_id, duration_minutes=ch.duration_minutes,
                                ends_at=start + timedelta(minutes=ch.duration_minutes), **values)
            db.session.add(room)
            db.session.flush()
            db.session.add(Event(kind="practice", event_type="speaking", starts_at=start, created_by_id=by_id, room_id=room.id,
                                 duration_minutes=ch.duration_minutes, tower_card=card, **values))
        else:
            update_details(ev, values)
            moved += bool(move(ev, start, ch.duration_minutes, now=now, tell=False))
            ev.room.ends_at = start + timedelta(minutes=ch.duration_minutes)     # closes on time, no spare half hour
    db.session.flush()
    return moved, keys


# ---------------------------------------------------------------- members
def tell_new_members(ch):
    """Once the challenge is published: tell every member who has not been told yet, on the platform and by the bot."""
    from .i18n import translate as t
    from .services import notify
    from .telegram import bot
    from .telegram.absence import lang_of
    link = url_for("member.tower_challenge", challenge_id=ch.id)
    texts = []
    for seat in ch.seats:
        if seat.told:
            continue
        seat.told = True
        notify(seat.user_id, "notif.tower_added", link, title=ch.title_en, title_ar=ch.title_ar)
        pr = seat.user.profile
        if bot.enabled() and pr and pr.telegram_chat_id:
            lang = lang_of(seat.user)
            texts.append((pr.telegram_chat_id, t("tg.tower_added", lang, name=html.escape(seat.user.first_name or ""),
                                                 title=html.escape(ch.t("title", lang))), t("tch.open", lang)))
    db.session.commit()
    for chat, text, button in texts:
        bot.send(chat, text, (button, bot.site_url() + link))


def tell_schedule_changed(ch):
    from .services import notify
    for seat in ch.seats:
        notify(seat.user_id, "notif.tower_changed", url_for("member.tower_challenge", challenge_id=ch.id),
               title=ch.title_en, title_ar=ch.title_ar)


def seat_of(ch, user):
    return TowerSeat.query.filter_by(challenge_id=ch.id, user_id=user.id).first() if user.is_authenticated else None


def event_seat(ev, user):
    """Does she have a seat in the challenge and track this session is for?"""
    card = ev.tower_card
    return bool(card and card.challenge.is_published and user.is_authenticated and TowerSeat.query.filter_by(
        challenge_id=card.challenge_id, track=card.track, user_id=user.id).first())


def event_member_ids(ev):
    card = ev.tower_card
    if card is None or not card.challenge.is_published:
        return set()
    return {uid for (uid,) in db.session.query(TowerSeat.user_id)
            .filter_by(challenge_id=card.challenge_id, track=card.track)}


def my_event_ids(user):
    """A query of the sessions of her challenges (to use inside an IN)."""
    return (db.session.query(Event.id).join(TowerCard, TowerCard.id == Event.tower_card_id)
            .join(TowerChallenge, TowerChallenge.id == TowerCard.challenge_id)
            .join(TowerSeat, (TowerSeat.challenge_id == TowerCard.challenge_id) & (TowerSeat.track == TowerCard.track))
            .filter(TowerSeat.user_id == user.id, TowerChallenge.is_published.is_(True)))


# ---------------------------------------------------------------- attendance
def _voice_seconds(events, user_id=None):
    """{(event id, user id): seconds talked in its room or its breakout rooms}."""
    rooms = {ev.room_id: ev.id for ev in events if ev.room_id}
    if not rooms:
        return {}
    root = db.func.coalesce(PracticeRoom.parent_id, PracticeRoom.id)
    q = (db.session.query(root, VoiceSession.user_id, db.func.sum(VoiceSession.seconds))
         .join(PracticeRoom, PracticeRoom.id == VoiceSession.room_id).filter(root.in_(list(rooms))))
    if user_id:
        q = q.filter(VoiceSession.user_id == user_id)
    return {(rooms[r], uid): int(s or 0) for r, uid, s in q.group_by(root, VoiceSession.user_id)}


def _needed(ev):
    return min(ATTEND_MINUTES, (ev.duration_minutes or 25) * 0.6) * 60


def attended_event_ids(user_id):
    """Challenge sessions she really took part in (for her points and badges)."""
    events = (Event.query.join(PracticeRoom, db.func.coalesce(PracticeRoom.parent_id, PracticeRoom.id) == Event.room_id)
              .join(VoiceSession, VoiceSession.room_id == PracticeRoom.id)
              .filter(Event.tower_card_id.isnot(None), VoiceSession.user_id == user_id).distinct().all())
    secs = _voice_seconds(events, user_id)
    return {ev.id for ev in events if secs.get((ev.id, user_id), 0) >= _needed(ev)}


def attendance(ch):
    """{card id: set of the member ids who attended}."""
    events = {c.id: c.event for c in day_cards(ch).values() if c.event}
    secs = _voice_seconds(events.values())
    return {cid: {uid for (eid, uid), s in secs.items() if eid == ev.id and s >= _needed(ev)} for cid, ev in events.items()}


# ---------------------------------------------------------------- what the pages show
def is_open(ch, day, now=None):
    """A card opens at the start of its day (a weekly card: of its week), so there is one card a day to think about."""
    return day <= sudan_today(now)


def member_view(ch, track, user, show_all=False):
    """Everything her page needs. show_all = the team looking at a track."""
    now = utcnow()
    cards, came = day_cards(ch, track), attendance(ch)
    members = {s.user_id for s in ch.seats_in(track)}
    weeks, nxt = {}, None
    for number, week, day in sessions(ch):
        card = cards.get((track, number))
        if card is None:
            continue
        start = card.event.starts_at if card.event else session_start(ch, card, day)
        end = start + timedelta(minutes=ch.duration_minutes)
        room = card.event.room if card.event else None
        if room and room.ends_at:
            end = max(end, room.ends_at)          # it was extended
        row = {"card": card, "week": week, "start": start, "local": to_local(start, SUDAN_OFFSET), "over": end < now,
               "mine": user.id in came.get(card.id, ()), "open": show_all or is_open(ch, to_local(start, SUDAN_OFFSET).date(), now),
               "room_open": bool(room and start - ROOM_EARLY <= now <= end)}
        weeks.setdefault(week, []).append(row)
        if not row["over"] and (nxt is None or start < nxt["start"]):
            nxt = row
    out = []
    for w, rows in weeks.items():
        begins = ch.starts_on + timedelta(weeks=w - 1)
        out.append({"number": w, "rows": rows, "came": sum(r["mine"] for r in rows), "goal": min(ch.min_per_week, len(rows)),
                    "extra": week_cards(ch, w, track) if show_all or is_open(ch, begins, now) else [],
                    "now": begins <= sudan_today(now) < begins + timedelta(weeks=1)})
    stones = sum(r["mine"] for w in out for r in w["rows"])
    group = sum(len(came.get(c.id, set()) & members) for c in cards.values())
    return {"weeks": out, "next": nxt, "stones": stones, "total": len(cards), "group": group,
            "week": next((w for w in out if w["now"]), None)}


def dashboard_card(user):
    """The challenge card on her dashboard: her running or coming challenge, until a week after its last session."""
    seats = (TowerSeat.query.join(TowerChallenge).filter(TowerSeat.user_id == user.id, TowerChallenge.is_published.is_(True))
             .order_by(TowerChallenge.starts_on).all())
    seat = next((s for s in seats if ends_on(s.challenge) + timedelta(days=7) >= sudan_today()), None)
    if seat is None:
        return None
    return {"challenge": seat.challenge, "seat": seat, **member_view(seat.challenge, seat.track, user)}
