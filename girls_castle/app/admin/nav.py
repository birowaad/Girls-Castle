"""The admin navigation: a couple of direct links plus a few labelled drop-down groups.

One list, used by templates/admin/_nav.html, so a new admin page is added in one place
and lands in the right group. An item only shows if the user may open it and the page
exists in this build (so optional pages such as the team group appear once they ship).
"""
from flask import current_app

# (endpoint, label key, staff only, other endpoints that count as "this page")
DIRECT = [
    ("admin.dashboard", "admin.overview", False, ()),
    ("admin.teach", "teach.title", False, ()),
]

GROUPS = [
    ("adminnav.courses", [
        ("admin.batches", "admin.batches", False,
         ("admin.batch_form", "admin.batch_detail", "admin.session_form", "admin.attendance")),
        ("admin.done_home", "donelog.title", False, ("admin.done_tasks",)),
        ("admin.follow_up", "fu.title", False, ()),
        ("admin.clinic", "clinic.admin_title", False, ()),
        ("admin.programs", "admin.programs", True,
         ("admin.program_form", "admin.content", "admin.course_report", "admin.daily_tasks", "admin.week_plan", "admin.partner_pairs", "admin.telegram_preview",
          "admin.telegram_media")),
        ("admin.summaries", "sfu.title", False, ("admin.summary_guide",)),
        ("admin.summary_score", "ssc.admin_title", True, ()),
        ("admin.course_feedback", "cfb.nav_insights", False, ()),
        ("admin.course_feedback_week", "cfb.week_nav", False, ()),
        ("admin.course_feedback_answers", "cfb.nav_answers", False, ("admin.course_feedback_one",)),
        ("admin.course_reviews", "crv.nav", False, ()),
        ("admin.instructors", "admin.instructors", True, ()),
        ("admin.contest_week", "contest.admin_title", True, ()),
        ("admin.tower2", "t2c.admin_title", False, ()),
    ]),
    ("adminnav.content", [
        ("admin.featured", "featured.title", False, ()),
        ("admin.books", "club.title", False, ("admin.book_edit",)),
        ("admin.challenges", "ch.admin_title", False, ("admin.challenge_edit",)),
        ("admin.tower_challenges", "tch.admin_title", True, ("admin.tower_challenge", "admin.tower_card", "admin.tower_card_new")),
        ("admin.wheel", "wheel.admin_title", True, ("admin.wheel_topic",)),
        ("admin.resources", "admin.resources", False, ()),
    ]),
    ("adminnav.members", [
        ("admin.members", "admin.members", True, ("admin.member_detail", "admin.member_new", "admin.member_edit",
                                                 "admin.member_delete", "admin.recording_delete",
                                                 "admin.placement_recording_delete")),
        ("admin.leads_page", "lead.admin_title", True, ()),
        ("admin.free_month", "fm.admin_title", True, ()),
        ("admin.placements", "admin.placements", False, ()),
        ("member.ranking", "rank2.admin", True, ()),
        ("admin.points", "pts.admin_title", True, ()),
        ("admin.contact", "contact.admin_title", True, ()),
        ("admin.open_towers_page", "otw.admin_title", True, ()),
        ("admin.coach_voice", "cvo.title", True, ()),
        ("admin.reviews", "review.admin_title", True, ()),
        ("admin.support", "support.admin_title", True, ()),
        ("admin.suggestions", "sug.admin_title", True, ()),
        ("admin.certificates", "cert.admin_title", False, ()),
        ("admin.signatures", "sig.title", False, ()),
    ]),
    ("adminnav.community", [
        ("admin.community", "admin.community", True, ()),
        ("events.templates", "evtpl.title", True, ()),
        ("events.exclusive", "paidev.admin_title", True, ()),
        ("admin.team_group", "team.title", True, ()),
    ]),
]


def _items(entries, user, endpoint):
    views = current_app.view_functions
    out = []
    for ep, label, staff_only, also in entries:
        if ep not in views or (staff_only and not user.is_staff):
            continue
        out.append({"endpoint": ep, "label": label, "current": endpoint == ep or endpoint in also})
    return out


def admin_menu(user, endpoint):
    """Direct links and non-empty groups for this user, with the current page marked."""
    endpoint = endpoint or ""
    groups = []
    for label, entries in GROUPS:
        items = _items(entries, user, endpoint)
        if items:
            groups.append({"label": label, "links": items, "current": any(i["current"] for i in items)})
    return {"direct": _items(DIRECT, user, endpoint), "groups": groups}
