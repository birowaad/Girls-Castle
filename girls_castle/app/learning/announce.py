"""Announce each challenge the day it starts: an in-platform notification to the members it is for (her level or
every level; for a Tower 1 challenge only the confirmed seats of its programme), and a ready-to-share line in the
team's Telegram group (events topic) so the team can post it on the channel. Runs with the reminders loop and
right after a trainer publishes a challenge that has already started. Each challenge is announced once."""
from datetime import date

from flask import url_for

from ..extensions import db
from ..models import Challenge, User, Role, MemberProfile, Enrollment, Batch, PAID_ENROLLMENT
from ..models.base import utcnow
from ..services import notify


def _audience(c):
    if c.program_id:
        q = (User.query.join(Enrollment, Enrollment.user_id == User.id).join(Batch, Batch.id == Enrollment.batch_id)
             .filter(Batch.program_id == c.program_id, Enrollment.status.in_(PAID_ENROLLMENT)))
    else:
        q = User.query.join(Role).filter(Role.name == "member")
    q = q.filter(User.is_active_account.is_(True))
    if c.level:
        q = q.join(MemberProfile, MemberProfile.user_id == User.id).filter(MemberProfile.english_level == c.level)
    return {u.id: u for u in q}.values()


def announce_challenges(today=None, only=None):
    today = today or date.today()
    q = Challenge.query.filter(Challenge.is_published.is_(True), Challenge.announced_at.is_(None),
                               Challenge.starts_on <= today, Challenge.ends_on >= today)
    if only is not None:
        q = q.filter(Challenge.id == only)
    done = 0
    for c in q.all():
        claimed = (Challenge.query.filter(Challenge.id == c.id, Challenge.announced_at.is_(None))
                   .update({"announced_at": utcnow()}, synchronize_session=False))
        db.session.commit()            # claim first so two workers never announce twice
        if not claimed:
            continue
        link = url_for("learning.challenge", challenge_id=c.id)
        for u in _audience(c):
            notify(u.id, "notif.challenge_new", link, title=c.title_en, title_ar=c.title_ar)
        db.session.commit()
        try:
            from ..telegram import team, bot
            kind = "أسبوعي" if c.period == "weekly" else "شهري"
            who = f" مع {c.trainer.full_name}" if c.trainer else ""
            team.alert("events", f"⭐ بدأ تحدٍّ {kind} جديد{who}: {c.title_ar}\n"
                                 f"حتى {c.ends_on.strftime('%d/%m')} · يضيف {c.practice_minutes()} دقيقة لساعات الطالبة\n"
                                 f"للمشاركة: {bot.site_url()}{link}")
        except Exception:   # an alert must never stop the announcement
            pass
        done += 1
    return done
