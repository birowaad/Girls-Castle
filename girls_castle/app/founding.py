"""Founding members (launch offer).

During the launch window a member shares her own link (/r/<code>) on social media. When enough *different* people
open it, she becomes a founding member automatically:
- full access: FOUNDING_DAYS (3 months) for a paid-course student, FOUNDING_DAYS_OTHERS (a month and a half) for others,
- a "Founding member" badge on her profile,
- FOUNDING_DISCOUNT % off every plan, for good,
- "Founding member" printed on her certificates.

Everything is decided on the server. A visit counts only when it is not the member herself, not a link-preview robot
(WhatsApp, Facebook, Telegram…), and comes from a network address not seen before for her link. Only a salted hash
of that address is stored.
"""
import hashlib
import hmac
import re
import secrets
from datetime import datetime, timedelta

from flask import current_app
from sqlalchemy.exc import IntegrityError

from .extensions import db
from .models.base import utcnow

BOT_UA = re.compile(r"bot|crawl|spider|slurp|preview|facebookexternalhit|facebookcatalog|whatsapp|telegram|twitter|"
                    r"linkedin|discord|slack|skype|embedly|pinterest|vkshare|quora|redditbot|bingpreview|headless|"
                    r"python-requests|curl|wget|httpclient|go-http|okhttp|java/", re.I)
CODE_ALPHABET = "abcdefghjkmnpqrstuvwxyz23456789"   # no look-alike letters (l/1, o/0)


def window_end():
    """Last moment the offer is open (end of FOUNDING_UNTIL, UTC), or None when switched off."""
    raw = (current_app.config.get("FOUNDING_UNTIL") or "").strip()
    if not raw or raw.lower() in ("off", "0", "no"):
        return None
    try:
        day = datetime.strptime(raw[:10], "%Y-%m-%d")
    except ValueError:
        current_app.logger.warning("FOUNDING_UNTIL=%r is not a date (YYYY-MM-DD); founding offer is off", raw)
        return None
    return day + timedelta(days=1)


def is_open(now=None):
    end = window_end()
    return bool(end and (now or utcnow()) < end)


def eligible(user):
    """Members and guests can earn it; trainers and admins already have full access."""
    return user is not None and not user.is_staff and not user.has_role("trainer") and not user.is_founding


def in_paid_course(user):
    """She has a confirmed seat (payment checked by the team) in a paid course, running or completed."""
    return any(e.paid and not e.batch.program.is_free for e in user.enrollments)


def offer_days(user=None):
    """Days of free full access the offer gives her: longer for students of a paid course."""
    paid = user is not None and getattr(user, "is_authenticated", False) and in_paid_course(user)
    return current_app.config["FOUNDING_DAYS" if paid else "FOUNDING_DAYS_OTHERS"]


def ensure_code(user):
    if not user.ref_code:
        from .models import User
        for _ in range(20):
            code = "".join(secrets.choice(CODE_ALPHABET) for _ in range(8))
            if not User.query.filter_by(ref_code=code).first():
                user.ref_code = code
                break
        db.session.commit()
    return user.ref_code


def visit_count(user):
    from .models import ReferralVisit
    return ReferralVisit.query.filter_by(referrer_id=user.id).count()


def visitor_hash(referrer_id, address):
    key = current_app.config["SECRET_KEY"].encode()
    return hmac.new(key, f"ref:{referrer_id}:{address or '-'}".encode(), hashlib.sha256).hexdigest()


def is_robot(user_agent):
    return not user_agent or bool(BOT_UA.search(user_agent))


def record_visit(referrer, address, user_agent, visitor=None):
    """Count one visit to `referrer`'s link. Returns True when this visit made her a founding member."""
    from .models import ReferralVisit
    if not is_open() or referrer is None or not referrer.is_active_account:
        return False
    if visitor is not None and getattr(visitor, "is_authenticated", False) and visitor.id == referrer.id:
        return False                      # opening her own link does not count
    if is_robot(user_agent):
        return False                      # link previews made by WhatsApp, Facebook, Telegram…
    db.session.add(ReferralVisit(referrer_id=referrer.id, visitor_hash=visitor_hash(referrer.id, address)))
    try:
        db.session.commit()
    except IntegrityError:                # the same person again
        db.session.rollback()
        return False
    if eligible(referrer) and visit_count(referrer) >= current_app.config["FOUNDING_VISITS"]:
        grant(referrer)
        return True
    return False


def grant(user, by_admin=False):
    """Make her a founding member: full access for offer_days(user), badge, discount, certificate line."""
    from .models import Achievement, MemberAchievement
    from .services import notify
    now = utcnow()
    user.founding_at = user.founding_at or now
    user.founding_until = max(user.founding_until or now, now) + timedelta(days=offer_days(user))
    ach = Achievement.query.filter_by(code="founding_member").first()
    if ach and not MemberAchievement.query.filter_by(user_id=user.id, achievement_id=ach.id).first():
        db.session.add(MemberAchievement(user_id=user.id, achievement_id=ach.id))
    from flask import url_for
    notify(user.id, "notif.founding", url_for("member.founding"), date=user.founding_until.strftime("%Y-%m-%d"))
    db.session.commit()
    current_app.logger.info("Founding member: user %s (%s)", user.id, "admin" if by_admin else "share link")


def revoke(user):
    from .models import Achievement, MemberAchievement
    ach = Achievement.query.filter_by(code="founding_member").first()
    if ach:
        MemberAchievement.query.filter_by(user_id=user.id, achievement_id=ach.id).delete()
    user.founding_at = user.founding_until = None
    db.session.commit()


def discounted(price, user=None):
    """Plan price for this member (founding members keep their discount for good)."""
    if user is not None and getattr(user, "is_authenticated", False) and user.is_founding:
        pct = current_app.config["FOUNDING_DISCOUNT"]
        value = round(price * (100 - pct) / 100, 2)
        return int(value) if value == int(value) else value
    return price
