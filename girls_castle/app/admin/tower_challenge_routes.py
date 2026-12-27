"""Admin > Content > Tower challenge: «تحدي برج يناير» and the ones after it (rules in app/tower_challenge.py).

The team makes the challenge (its topic cards come ready), adds members to one of the two levels, edits the cards, adds
weekly cards and publishes. Saving anything brings the coming sessions in line."""
from datetime import date, datetime, timedelta

from flask import abort, flash, redirect, render_template, request, url_for
from flask_login import current_user

from .. import tower_challenge as svc
from ..decorators import role_required
from ..events.timing import SUDAN_OFFSET, clock, to_local, to_utc
from ..extensions import db
from ..forms import ConfirmForm
from ..i18n import get_locale, translate as t
from ..models import (Event, MemberProfile, Role, TowerCard, TowerChallenge, TowerSeat, TRACKS, User, SUPER_ADMIN, ADMIN,
                      MEMBER)
from ..models.base import utcnow
from .routes import bp, _confirm

STAFF = (SUPER_ADMIN, ADMIN)
SEARCH_LIMIT = 30


def _say(ar, en):
    return ar if get_locale() == "ar" else en


def _apply(ch):
    """Save, and carry the change over to the coming sessions. Returns how many of them moved."""
    moved, keys = svc.sync(ch, current_user.id)
    db.session.commit()
    from ..practice.files import free
    free(keys)
    return moved


def _back(ch, anchor=None, **args):
    return redirect(url_for("admin.tower_challenge", challenge_id=ch.id, _anchor=anchor, **args))


@bp.route("/tower-challenges", methods=["GET", "POST"])
@role_required(*STAFF)
def tower_challenges():
    if request.method == "POST":
        _confirm()
        start = svc.first_start()
        from ..i18n import AR_MONTHS
        ch = TowerChallenge(title_ar=f"تحدي برج {AR_MONTHS[start.month - 1]}", title_en=f"{start.strftime('%B')} Tower Challenge",
                            starts_on=start, weeks=3, weekdays="2,3,6", created_by_id=current_user.id)
        db.session.add(ch)
        svc.ensure_cards(ch)
        db.session.commit()
        flash(_say("أُنشئ التحدي مسودةً، وبطاقاته جاهزة للمراجعة.", "The challenge is ready as a draft, with its cards to review."), "success")
        return _back(ch)
    rows = TowerChallenge.query.order_by(TowerChallenge.starts_on.desc(), TowerChallenge.id.desc()).all()
    return render_template("admin/tower_challenges.html", rows=rows, ends_on=svc.ends_on, tracks=TRACKS, confirm=ConfirmForm())


def _search(ch, q):
    """Members to add: not in this challenge yet, matching the name, email or Telegram username."""
    q = (q or "").strip().lstrip("@")
    taken = db.session.query(TowerSeat.user_id).filter_by(challenge_id=ch.id)
    query = (User.query.join(Role).filter(Role.name == MEMBER, User.is_active_account.is_(True), User.id.notin_(taken))
             .outerjoin(MemberProfile))
    if q:
        like = f"%{q}%"
        query = query.filter(User.full_name.ilike(like) | User.email.ilike(like) | MemberProfile.telegram_username.ilike(like))
    return query.order_by(User.full_name).limit(SEARCH_LIMIT).all()


@bp.route("/tower-challenges/<int:challenge_id>", methods=["GET", "POST"])
@role_required(*STAFF)
def tower_challenge(challenge_id):
    ch = db.get_or_404(TowerChallenge, challenge_id)
    if request.method == "POST":
        _confirm()
        error = _save_settings(ch)
        if error:
            db.session.rollback()
            flash(error, "error")
            return _back(ch, "settings")
        svc.ensure_cards(ch)
        if _apply(ch):
            svc.tell_schedule_changed(ch)
            db.session.commit()
        flash(t("flash.saved"), "success")
        return _back(ch, "settings")
    came = svc.attendance(ch)
    cards = svc.day_cards(ch)
    weeks, week_of = {}, {}
    for number, week, day in svc.sessions(ch):
        pair = [cards.get((track, number)) for track in TRACKS]
        week_of[number] = week
        weeks.setdefault(week, []).append({"number": number, "cells": [
            {"card": c, "came": len(came.get(c.id, ())), "start": to_local(svc.session_start(ch, c, day), SUDAN_OFFSET)}
            for c in pair if c]})
    seats = {}
    for track in TRACKS:
        seats[track] = []
        for s in ch.seats_in(track):
            per_week = {w: 0 for w in weeks}
            for (tr, number), c in cards.items():
                if tr == track and s.user_id in came.get(c.id, ()):
                    per_week[week_of[number]] += 1
            seats[track].append({"seat": s, "weeks": per_week, "total": sum(per_week.values())})
    q = request.args.get("q", "")
    return render_template("admin/tower_challenge.html", ch=ch, weeks=weeks, extra={w: svc.week_cards(ch, w) for w in weeks},
                           tracks=TRACKS, seats=seats, q=q, found=_search(ch, q), limit=SEARCH_LIMIT, ends=svc.ends_on(ch),
                           clock=lambda dt: clock(dt, get_locale()), minutes=svc.MINUTES, max_weeks=svc.MAX_WEEKS,
                           today=svc.sudan_today(), started=_has_history(ch), confirm=ConfirmForm())


def _save_settings(ch):
    """Fill the challenge from the form. Returns an error to show, or None."""
    f = request.form
    title_ar, title_en = (f.get("title_ar") or "").strip()[:120], (f.get("title_en") or "").strip()[:120]
    days = sorted({int(d) for d in f.getlist("weekdays") if d.isdigit() and 0 <= int(d) <= 6})
    try:
        start = date.fromisoformat(f.get("starts_on", ""))
        hhmm = datetime.strptime(f.get("local_time", "")[:5], "%H:%M").strftime("%H:%M")
    except ValueError:
        return _say("اختاري تاريخ البداية والوقت.", "Choose the start date and the time.")
    if not (title_ar or title_en):
        return _say("اكتبي اسم التحدي.", "Write the challenge's name.")
    if not 1 <= len(days) <= svc.MAX_DAYS:
        return _say(f"اختاري من يوم إلى {svc.MAX_DAYS} أيام في الأسبوع.", f"Choose 1 to {svc.MAX_DAYS} days a week.")
    if start != ch.starts_on and _has_history(ch):
        return _say("بدأت جلسات التحدي، فلا يمكن تغيير تاريخ البداية.", "Sessions have started, so the start date can't change.")
    if ",".join(map(str, days)) != ",".join(map(str, ch.weekday_list())) and _has_history(ch):
        return _say("بدأت جلسات التحدي، فلا يمكن تغيير الأيام. يمكنكِ نقل جلسة واحدة من بطاقتها.",
                    "Sessions have started, so the days can't change. You can move a single session from its card.")
    ch.title_ar, ch.title_en = title_ar or title_en, title_en or title_ar
    ch.starts_on, ch.local_time, ch.weekdays = start, hhmm, ",".join(map(str, days))
    ch.weeks = min(max(f.get("weeks", type=int) or ch.weeks, 1), svc.MAX_WEEKS)
    ch.duration_minutes = f.get("duration", type=int) if f.get("duration", type=int) in svc.MINUTES else ch.duration_minutes
    seated = max(len(ch.seats_in(track)) for track in TRACKS)
    ch.capacity = max(min(max(f.get("capacity", type=int) or ch.capacity, 2), 50), seated)
    ch.min_per_week = min(max(f.get("min_per_week", type=int) or ch.min_per_week, 1), len(days))
    return None


def _has_history(ch):
    """Did one of its sessions already start? Then its members' stones depend on it."""
    return (db.session.query(Event.id).join(TowerCard, TowerCard.id == Event.tower_card_id)
            .filter(TowerCard.challenge_id == ch.id, Event.starts_at <= utcnow()).first() is not None)


@bp.route("/tower-challenges/<int:challenge_id>/publish", methods=["POST"])
@role_required(*STAFF)
def tower_challenge_publish(challenge_id):
    _confirm()
    ch = db.get_or_404(TowerChallenge, challenge_id)
    on = request.form.get("on") == "1"
    if on:
        blank = [c for c in svc.day_cards(ch).values() if c.is_blank]
        if blank:
            flash(_say(f"أكملي أولًا {len(blank)} من البطاقات الفارغة في الجدول.", f"First fill in the {len(blank)} empty cards in the schedule."), "error")
            return _back(ch, "schedule")
        if svc.ends_on(ch) < svc.sudan_today():
            flash(_say("انتهت أيام هذا التحدي. غيّري تاريخ البداية أولًا.", "This challenge's days are over. Change the start date first."), "error")
            return _back(ch, "settings")
    ch.is_published = on
    _apply(ch)
    if on:
        svc.tell_new_members(ch)
        flash(_say("نُشر التحدي، وظهرت البطاقة عند المشتركات المضافات.", "Published. The added members now see the card."), "success")
    else:
        flash(_say("أُخفي التحدي وأُلغيت جلساته القادمة. تعود الجلسات عند نشره مرة أخرى.", "Hidden, and its coming sessions were cancelled. Publishing it again brings them back."), "info")
    return _back(ch)


@bp.route("/tower-challenges/<int:challenge_id>/delete", methods=["POST"])
@role_required(*STAFF)
def tower_challenge_delete(challenge_id):
    _confirm()
    ch = db.get_or_404(TowerChallenge, challenge_id)
    if _has_history(ch):
        flash(_say("بدأت جلسات هذا التحدي، وحذفه يمحو حضور العضوات. يمكنكِ إخفاؤه بدل ذلك.", "This challenge has started, and deleting it would erase attendance. You can hide it instead."), "error")
        return _back(ch)
    ch.is_published = False
    _apply(ch)
    db.session.delete(ch)
    db.session.commit()
    flash(t("flash.deleted"), "info")
    return redirect(url_for("admin.tower_challenges"))


# ---------------------------------------------------------------- members
@bp.route("/tower-challenges/<int:challenge_id>/members", methods=["POST"])
@role_required(*STAFF)
def tower_challenge_members(challenge_id):
    _confirm()
    ch = db.get_or_404(TowerChallenge, challenge_id)
    track = request.form.get("track")
    if track not in TRACKS:
        flash(_say("اختاري المستوى.", "Choose the level."), "error")
        return _back(ch, "members", q=request.form.get("q") or None)
    ids = {int(x) for x in request.form.getlist("user_id") if x.isdigit()}
    users = (User.query.join(Role).filter(User.id.in_(ids), Role.name == MEMBER).all() if ids else [])
    users = [u for u in users if not svc.seat_of(ch, u)]
    if not users:
        flash(_say("اختاري عضوة واحدة على الأقل.", "Choose at least one member."), "error")
        return _back(ch, "members", q=request.form.get("q") or None)
    left = ch.capacity - len(ch.seats_in(track))
    if len(users) > left:
        flash(_say(f"المقاعد الباقية في هذا المستوى: {max(left, 0)}. زيدي المقاعد من الإعدادات أو اختاري عددًا أقل.",
                   f"Seats left in this level: {max(left, 0)}. Raise the seats in the settings or choose fewer members."), "error")
        return _back(ch, "members", q=request.form.get("q") or None)
    for u in users:
        ch.seats.append(TowerSeat(user_id=u.id, track=track))
    db.session.commit()
    if ch.is_published:
        svc.tell_new_members(ch)
    flash(_say(f"أُضيف {len(users)} إلى {t('tch.track.' + track)}.", f"Added {len(users)} to {t('tch.track.' + track)}."), "success")
    return _back(ch, "members")


@bp.route("/tower-seats/<int:seat_id>", methods=["POST"])
@role_required(*STAFF)
def tower_seat(seat_id):
    _confirm()
    seat = db.get_or_404(TowerSeat, seat_id)
    ch = seat.challenge
    if request.form.get("action") == "remove":
        db.session.delete(seat)
    else:
        track = next((x for x in TRACKS if x != seat.track))
        if len(ch.seats_in(track)) >= ch.capacity:
            flash(_say("لا مقاعد باقية في المستوى الآخر.", "No seats left in the other level."), "error")
            return _back(ch, "members")
        seat.track = track
    db.session.commit()
    flash(t("flash.saved"), "success")
    return _back(ch, "members")


# ---------------------------------------------------------------- cards
def _fill_card(card):
    f = request.form
    for name, n in (("title_ar", 160), ("title_en", 160), ("questions", 3000), ("words", 3000), ("practice_ar", 2000),
                    ("practice_en", 2000)):
        setattr(card, name, (f.get(name) or "").strip()[:n])
    return bool(card.title_ar or card.title_en)


def _card_page(ch, card):
    day = next((d for n, _, d in svc.sessions(ch) if card.kind == "day" and n == card.number), None)
    start = to_local(svc.session_start(ch, card, day), SUDAN_OFFSET) if day else None
    return render_template("admin/tower_card.html", ch=ch, card=card, start=start, tracks=TRACKS, confirm=ConfirmForm(),
                           weeks=ch.weeks, over=bool(card.event and card.event.starts_at <= utcnow()))


@bp.route("/tower-challenges/<int:challenge_id>/week-card", methods=["GET", "POST"])
@role_required(*STAFF)
def tower_card_new(challenge_id):
    ch = db.get_or_404(TowerChallenge, challenge_id)
    week = min(max(request.values.get("week", 1, type=int), 1), ch.weeks)
    track = request.values.get("track") if request.values.get("track") in TRACKS else None
    card = TowerCard(kind="week", number=week, track=track)
    if request.method == "POST":
        _confirm()
        if _fill_card(card):
            ch.cards.append(card)
            db.session.commit()
            flash(t("flash.saved"), "success")
            return _back(ch, f"week-{week}")
        flash(_say("اكتبي عنوان البطاقة.", "Write the card's title."), "error")
    return _card_page(ch, card)


@bp.route("/tower-cards/<int:card_id>", methods=["GET", "POST"])
@role_required(*STAFF)
def tower_card(card_id):
    card = db.get_or_404(TowerCard, card_id)
    ch = card.challenge
    if request.method == "GET":
        return _card_page(ch, card)
    _confirm()
    week = card.number
    if not _fill_card(card):
        db.session.rollback()
        flash(_say("اكتبي عنوان البطاقة.", "Write the card's title."), "error")
        return redirect(url_for("admin.tower_card", card_id=card_id))
    if card.kind == "week":
        week = card.number = min(max(request.form.get("week", type=int) or card.number, 1), ch.weeks)
        card.track = request.form.get("track") if request.form.get("track") in TRACKS else None
    else:
        slot = next(((w, d) for n, w, d in svc.sessions(ch) if n == card.number), None)
        if slot is None:
            abort(404)
        week = slot[0]
        if not (card.event and card.event.starts_at <= utcnow()):
            error = _move_session(ch, card, slot[1])
            if error:
                db.session.rollback()
                flash(error, "error")
                return redirect(url_for("admin.tower_card", card_id=card_id))
    if _apply(ch):
        from ..services import notify
        for seat in ch.seats_in(card.track):
            notify(seat.user_id, "notif.tower_changed", url_for("member.tower_challenge", challenge_id=ch.id),
                   title=ch.title_en, title_ar=ch.title_ar)
        db.session.commit()
    flash(t("flash.saved"), "success")
    return _back(ch, f"week-{week}")


def _move_session(ch, card, day):
    """The time typed for this one session. The challenge's own day and time = back to following the challenge."""
    raw = request.form.get("starts_at") or ""
    current = svc.session_start(ch, card, day)
    card_time, card.starts_at = card.starts_at, None
    usual = svc.session_start(ch, card, day)
    if not raw:
        return None
    try:
        start = to_utc(datetime.strptime(raw[:16], "%Y-%m-%dT%H:%M"), SUDAN_OFFSET)
    except ValueError:
        card.starts_at = card_time
        return _say("الموعد غير صحيح.", "The time is not valid.")
    if start != current and start <= utcnow() + timedelta(minutes=5):
        card.starts_at = card_time
        return _say("اختاري موعدًا قادمًا.", "Choose a time in the future.")
    card.starts_at = None if start == usual else start
    return None


@bp.route("/tower-cards/<int:card_id>/delete", methods=["POST"])
@role_required(*STAFF)
def tower_card_delete(card_id):
    _confirm()
    card = db.get_or_404(TowerCard, card_id)
    if card.kind != "week":     # a session's card is edited, not deleted
        abort(400)
    ch, week = card.challenge, card.number
    db.session.delete(card)
    db.session.commit()
    flash(t("flash.deleted"), "info")
    return _back(ch, f"week-{week}")
