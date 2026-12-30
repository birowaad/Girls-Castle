"""Her profile card inside each tower of the castle.

Every tower shows the same card, built the same way: her name, title, level and her achievement hours and
minutes, counted by journey.practice_time() (live lessons, ended events, real voice-room time and finished
challenges). Under it, each tower adds its own part:

- Tower 1 (Speaking Courses, paid): her seats and whether the payment is confirmed (only then the course opens).
- Tower 2 (Way to Speak, free): the weekly / monthly challenges she finished, with the minutes each one added.
- Tower 3 (Community): events and Book Club discussions she joined, her posts and comments.
- Tower 4 (Growth): her badges.

Any member can enter any tower; only Tower 1's course content waits for a confirmed payment.
"""
from .models.base import utcnow

TOWERS = (1, 2, 3, 4)


def tower_label(num):
    """The short name on a tower chip: "Tower 1" / "Tower 2", then "The Moat: Community" / "The Moat: Growth".
    Names only (Abeer 2026-12-29): the castle has two towers, and the moat holds what were towers 3 and 4.
    The numbers 3 and 4, their pages and their open / closed switches stay as they were."""
    from .i18n import translate as t
    return t("tw.tower_n", n=num) if num < 3 else t("tw.moat_of", name=t(f"cv.name{num}"))


def tower_profile(user, num):
    """Everything the profile card needs, or None for a visitor who is not signed in."""
    if user is None or not getattr(user, "is_authenticated", False):
        return None
    from .journey import practice_time, contribution, rank_for, shows_rank, week_start, month_start
    stats = contribution(user)
    card = {"tower": num, "user": user, "time": practice_time(user), "minutes": stats["minutes"],
            "rank": rank_for(stats) if shows_rank(user) else None,
            "level": user.profile.english_level if user.profile else None}
    from .points import balance
    card["points"] = balance(user, stats)
    if num in (1, 2):      # the English towers: her placement test, free the first time and once a month
        card["placement"] = _placement(user, card["points"]["balance"])
    if num == 1:
        card["seats"] = _seats(user)
    elif num == 2:
        card["challenges"] = _challenges(user, week_start(), month_start())
        from .tower2 import achievement
        card["t2"] = achievement(user)      # her achievement level as a self-learner (share of open challenges done)
    elif num == 3:
        card["community"] = {"events": stats["events"], "sessions": stats["sessions"], "talk": stats["talk"]}
    elif num == 4:
        from .journey import badge_progress, next_badge
        badges = badge_progress(user, stats)
        card["badges"] = {"earned": [b for b in badges if b["earned"]], "total": len(badges), "next": next_badge(badges)}
    return card


def _seats(user):
    """Only her own current courses: a confirmed seat in a batch that has not ended, then seats waiting for payment
    (app/my_courses.py). Finished courses are on "My courses"."""
    from .my_courses import tower1
    m = tower1(user)
    return m["current"] + m["waiting"]


def _challenges(user, ws, ms):
    from .journey import finished_challenges
    from .models import ChallengeEntry
    done = finished_challenges(user.id)
    rows = [{"c": e.challenge, "e": e, "minutes": e.challenge.practice_minutes(), "when": e.done_at} for e in done]
    open_n = ChallengeEntry.query.filter_by(user_id=user.id, status="joined").count()
    return {"rows": rows, "n": len(rows), "minutes": sum(r["minutes"] for r in rows),
            "weekly": sum(1 for r in rows if r["c"].period == "weekly"),
            "monthly": sum(1 for r in rows if r["c"].period == "monthly"),
            "week_minutes": sum(r["minutes"] for r in rows if r["when"] >= ws),
            "month_minutes": sum(r["minutes"] for r in rows if r["when"] >= ms),
            "open": open_n, "now": utcnow()}


def _placement(user, have):
    """Her placement test in Towers 1 and 2: {last, level, free_from, paid, cost, balance, enough}.
    free_from is None when she can take it now for free (first time, or 30 days since her last test)."""
    from datetime import timedelta
    from flask import current_app
    from .placement.routes import RETAKE_DAYS, paid_retake, early_retake
    from .models import PlacementAttempt
    from .points import setting
    last = (PlacementAttempt.query.filter_by(user_id=user.id)
            .order_by(PlacementAttempt.created_at.desc()).first())
    free_from = None
    if last is not None and not user.has_role("super_admin", "admin", "trainer"):
        when = last.created_at + timedelta(days=int(current_app.config.get("PLACEMENT_RETAKE_DAYS", RETAKE_DAYS)))
        if when > utcnow() and not early_retake(user, last)["ok"]:
            free_from = when
    cost = setting("placement_retake_points")
    return {"last": last, "level": user.profile.english_level if user.profile else None, "free_from": free_from,
            "paid": bool(free_from and paid_retake(user.id, last)), "cost": cost, "balance": have, "enough": have >= cost}


# ---- which tower a page belongs to (for the tower cards shown at the top of every member page) ----
_TOWER_OF = (
    (1, ("programs.", "courses.", "events.", "practice.", "wheel.", "member.clinic")),
    (2, ("learning.", "placement.", "coach.")),
    (3, ("community.", "bookclub.")),
)
# Pages that already show the large tower cards themselves, or where a bar would get in the way
# (live voice rooms / calls, the companion pop-up, sign-in pages, the admin area).
_NO_BAR = ("admin.", "auth.", "companion.", "telegram.", "main.tower", "learning.index", "member.dashboard",
           "member.clinic", "practice.room")


def tower_for(endpoint, program=None):
    """The tower (1-4) a page belongs to, or 0 for pages that sit outside the towers (home, profile, search...).
    A course page follows its programme's tower (Tower 2 hosts the free Phonetics / Shadowing courses)."""
    ep = endpoint or ""
    if program is not None and getattr(program, "tower", None) and ep.startswith(("courses.", "programs.", "coach.")):
        return program.tower
    for num, prefixes in _TOWER_OF:
        if ep.startswith(prefixes):
            return num
    return 0


def bar_towers(endpoint, program=None):
    """The towers shown in the slim bar. A paid course's own pages (its page, content, lessons and coach) leave out
    Tower 2, Way to Speak: the course is separate from the free self-study tower (Abeer 2026-12-28)."""
    if program is not None and tower_for(endpoint, program) == 1:
        return tuple(n for n in TOWERS if n != 2)
    return TOWERS


def shows_tower_bar(endpoint, user, view_args=None):
    """True when the slim tower cards go at the top of the page: signed-in members, on every page except the ones above.
    Her own profile page already shows the large cards."""
    if not getattr(user, "is_authenticated", False) or not endpoint:
        return False
    if endpoint.startswith(_NO_BAR) or endpoint in ("static", "main.healthz"):
        return False
    if endpoint == "member.person" and (view_args or {}).get("user_id") == user.id:
        return False
    return True


# ---- which towers are open (Abeer 2026-12-20: Tower 1 first with a real course batch, Tower 2 a month later, then 3 and 4) ----
# A closed tower's card stays on the page with a "مغلق" badge but no link (home page, tower cards, the menu).
# Change it at Admin > Members > Open towers; until the admin saves, DEFAULT_OPEN_TOWERS is used.
# Only the cards are closed: a direct link (/tower/2/, /learning/...) still opens the page. The team (admins,
# trainers) keep working links on the closed cards so they can prepare a tower before it opens.
DEFAULT_OPEN_TOWERS = (1,)
OPEN_TOWERS_KEY = "open_towers"


def _parse(raw):
    out = []
    for part in str(raw or "").replace(" ", "").split(","):
        if part.isdigit() and int(part) in TOWERS and int(part) not in out:
            out.append(int(part))
    return tuple(sorted(out))


def open_towers():
    """The towers whose cards link (a tuple, e.g. (1,) or (1, 2))."""
    from flask import g, has_app_context
    if not has_app_context():
        return DEFAULT_OPEN_TOWERS
    if "_open_towers" not in g:
        from .extensions import db
        from .models import SiteSetting
        try:
            row = db.session.get(SiteSetting, OPEN_TOWERS_KEY)
        except Exception:      # table not created yet
            db.session.rollback()
            row = None
        g._open_towers = _parse(row.value) if row is not None else DEFAULT_OPEN_TOWERS
    return g._open_towers


def tower_open(num):
    """True when tower `num`'s card is open for members."""
    return num in open_towers()


def tower_link_on(num, user=None):
    """True when the card for tower `num` should be a link for this visitor: the tower is open, or she is on the team."""
    if tower_open(num):
        return True
    return bool(user is not None and getattr(user, "is_authenticated", False) and user.has_role("super_admin", "admin", "trainer"))


def save_open_towers(nums):
    """Save which towers are open (any iterable of 1-4). An empty choice is saved as 'no tower open'."""
    from flask import g
    from .extensions import db
    from .models import SiteSetting
    value = ",".join(str(n) for n in _parse(",".join(str(n) for n in nums))) or "0"
    row = db.session.get(SiteSetting, OPEN_TOWERS_KEY)
    if row is None:
        db.session.add(SiteSetting(key=OPEN_TOWERS_KEY, value=value))
    else:
        row.value = value
    g.pop("_open_towers", None)


def tower_of_path(target):
    """The tower (1-4) a local link such as "/tower/2/" or "/learning/#challenges" leads into, or 0."""
    from urllib.parse import urlsplit
    from flask import current_app
    from werkzeug.exceptions import HTTPException
    parts = urlsplit(target or "")
    if parts.scheme or parts.netloc or not parts.path.startswith("/"):
        return 0
    try:
        endpoint, args = current_app.url_map.bind("localhost").match(parts.path, method="GET")
    except HTTPException:     # 404, or a redirect such as a missing trailing slash
        try:
            endpoint, args = current_app.url_map.bind("localhost").match(parts.path.rstrip("/") + "/", method="GET")
        except HTTPException:
            return 0
    if endpoint == "main.tower":
        return args.get("num", 0) if args.get("num") in TOWERS else 0
    return tower_for(endpoint)


def leads_to_closed_tower(target, user=None):
    """True when a link would take this member into a tower that is still closed (the team may always go in).
    Used after sign-up / sign-in so that a new member is never dropped inside a closed tower (Abeer 2026-12-20)."""
    num = tower_of_path(target)
    return bool(num) and not tower_link_on(num, user)
