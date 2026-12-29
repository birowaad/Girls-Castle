"""Where members come from, and who wants the next paid course.

Source: the first page she opens may say it (?ref=telegram or ?utm_source=telegram in the post's link), otherwise the
site she came from does (Facebook, Telegram, Google...). Only that one word is kept, in her own session cookie, and
saved on her profile (MemberProfile.signup_source) when she opens an account. Nothing is sent to anyone.
A link that names its source wins over what the browser reported; a member's share link /r/<code> is "friend".

Next course: MemberProfile.program_interest_id is the programme she chose when she signed up;
MemberProfile.course_interest_at is the moment she asked to hear about the next batch (the button on the course page and
the membership page, or «الكورس الجاي» written to the bot). The team sees both at Admin > Members > Leads.
"""
import re
from urllib.parse import urlsplit

from flask import request, session

from .extensions import db
from .models.base import utcnow

SOURCES = ("telegram", "facebook", "whatsapp", "instagram", "tiktok", "youtube", "x", "google", "friend")
LINKS = SOURCES[:5]            # the ready links on the admin page
ALIASES = {"tg": "telegram", "fb": "facebook", "wa": "whatsapp", "ig": "instagram", "insta": "instagram",
           "tt": "tiktok", "yt": "youtube", "twitter": "x"}
HOSTS = {"facebook.com": "facebook", "fb.com": "facebook", "fb.me": "facebook", "messenger.com": "facebook",
         "com.facebook.katana": "facebook", "t.me": "telegram", "telegram.org": "telegram", "telegram.me": "telegram",
         "org.telegram.messenger": "telegram", "wa.me": "whatsapp", "whatsapp.com": "whatsapp", "com.whatsapp": "whatsapp",
         "instagram.com": "instagram", "com.instagram.android": "instagram", "tiktok.com": "tiktok",
         "youtube.com": "youtube", "youtu.be": "youtube", "x.com": "x", "twitter.com": "x", "t.co": "x"}
NEXT_COURSE = re.compile(r"الكورس\s+(?:الجاي|الجاى|القادم)")   # what the posts and messages ask her to write


def _clean(raw):
    word = re.sub(r"[^a-z0-9_-]", "", (raw or "").strip().lower())[:24]
    return ALIASES.get(word, word) or None


def _from_referrer():
    host = (urlsplit(request.referrer or "").hostname or "").lower()
    if re.fullmatch(r"www\.google\.[a-z.]{2,6}", host):      # the search page, never accounts.google.com (sign-in)
        return "google"
    return next((src for known, src in HOSTS.items() if host == known or host.endswith("." + known)), None)


def remember_source():
    """Before each page a visitor opens: keep where she came from."""
    said = _clean(request.args.get("ref") or request.args.get("utm_source"))
    if said:
        session["src"] = said
    elif "src" not in session:
        found = _from_referrer() or ("facebook" if request.args.get("fbclid") else None)
        if found:
            session["src"] = found


def came_from_friend():
    session.setdefault("src", "friend")


def on_signup(profile):
    """Her new profile gets the source, and the next-course request she started as a visitor. The caller commits."""
    profile.signup_source = session.pop("src", None)
    wanted = session.pop("want_course", None)
    if wanted and wanted == profile.program_interest_id:
        profile.course_interest_at = utcnow()


def source_name(code, lang=None):
    from .i18n import translate
    if not code:
        return "—"
    return translate(f"lead.src.{code}", lang) if code in SOURCES else code


# ---------------------------------------------------------------- the next course
def ask_next_course(user, program=None):
    """Keep her request and tell the team, once. The caller has a member with a profile. Commits."""
    from .telegram import team
    pr = user.profile
    changed = program is not None and pr.program_interest_id != program.id
    if program is not None:
        pr.program_interest_id = program.id
    if pr.course_interest_at is not None and not changed:
        db.session.commit()
        return False
    pr.course_interest_at = utcnow()
    db.session.commit()
    name = pr.program_interest.name_ar if pr.program_interest else "الكورس القادم"
    team.alert("courses", f"📝 تريد موعد الدفعة القادمة: {user.first_name}"
                          f"{' @' + pr.telegram_username if pr.telegram_username and not pr.telegram_username.startswith('+') else ''}"
                          f" · {name}\nالقائمة كاملة: لوحة الإدارة ← العضوات ← المهتمات والمصادر")
    return True


def waits_for_next(user, program):
    """She asked to hear about this programme's next batch and has not taken a seat since."""
    pr = user.profile if user.is_authenticated else None
    return bool(pr and pr.course_interest_at and pr.program_interest_id == program.id and not _seated(user, pr))


def _seated(user, pr):
    """She took a seat after asking (or, for the sign-up choice alone, any seat in that programme)."""
    return any(e.status != "withdrawn" and (pr.program_interest_id is None or e.batch.program_id == pr.program_interest_id)
               and (pr.course_interest_at is None or e.created_at >= pr.course_interest_at) for e in user.enrollments)


def interested():
    """Active members who want a course and have no seat yet: those who asked for the next batch first, newest first."""
    from .models import MEMBER, MemberProfile, Role, User
    users = (User.query.join(MemberProfile).join(Role)
             .filter(Role.name == MEMBER, User.is_active_account.is_(True),
                     db.or_(MemberProfile.course_interest_at.isnot(None), MemberProfile.program_interest_id.isnot(None)))
             .order_by(User.id.desc()).all())
    rows = [u for u in users if not _seated(u, u.profile)]
    rows.sort(key=lambda u: (u.profile.course_interest_at is None, -(u.profile.course_interest_at or u.created_at).timestamp()))
    return rows


def by_source(days=None):
    """[(source or None, members who signed up)], most first."""
    from datetime import timedelta
    from .models import MEMBER, MemberProfile, Role, User
    n = db.func.count(User.id)
    q = (db.session.query(MemberProfile.signup_source, n).join(User, User.id == MemberProfile.user_id)
         .join(Role, Role.id == User.role_id).filter(Role.name == MEMBER))
    if days:
        q = q.filter(User.created_at >= utcnow() - timedelta(days=days))
    return q.group_by(MemberProfile.signup_source).order_by(n.desc()).all()
