"""Which botanical background (and which kind of motion) each page gets.

Art: blossom (cherry-blossom photo), oleander (Prang lithograph), rose (Redouté).
Motion, chosen by what the page is for:
  petals     welcome and "well done" pages: gentle sway + a few falling petals
  celebrate  wall of honour: one gold/confetti burst behind the content
  sway       browsing pages: the branch sways gently a few times
  breathe    speaking coach and practice hub: a slow 8s "breathe in, breathe out"
             fade, a calm cue before speaking
  still      focus pages (lessons, tests, live rooms, long reading): no motion,
             lighter art
All motion stops by itself, and none runs for reduced-motion or accessibility mode.
"""

PAGES = {
    # welcome
    "main.home": ("blossom", "petals"),
    "main.guest_tour": ("blossom", "petals"),
    "auth.login": ("oleander", "petals"),
    "auth.register": ("oleander", "petals"),
    # celebrations
    "member.honor": ("rose", "celebrate"),
    "member.achievements": ("blossom", "petals"),
    "placement.result": ("blossom", "petals"),
    "practice.well_done": ("blossom", "petals"),
    "member.streak": ("rose", "sway"),
    "member.ranking": ("rose", "sway"),
    # speaking
    "coach.page": ("blossom", "breathe"),
    "companion.page": ("blossom", "breathe"),
    "practice.index": ("oleander", "breathe"),
    "practice.room": ("oleander", "still"),
    # learning and tests
    "learning.index": ("rose", "sway"),
    "courses.course": ("rose", "sway"),
    "courses.lesson": ("rose", "still"),
    "courses.circle": ("rose", "still"),
    "courses.media_page": ("rose", "still"),
    "placement.test": ("blossom", "still"),
    "level.test": ("blossom", "still"),
    "level.result": ("blossom", "sway"),
    # reading
    "bookclub.book": ("rose", "still"),
    "bookclub.read": ("rose", "still"),
    "main.guidelines": ("rose", "still"),
    "main.privacy": ("rose", "still"),
    "main.terms": ("rose", "still"),
    "main.verify_certificate": ("rose", "still"),
    "community.topic": ("oleander", "still"),
    "member.review": ("rose", "still"),
    "member.course_feedback": ("rose", "still"),
    "member.week_survey": ("rose", "still"),
    "member.course_feedback_thanks": ("blossom", "petals"),
    "member.course_review": ("rose", "still"),
    "main.search": ("blossom", "still"),
    # browsing
    "bookclub.index": ("rose", "sway"),
    "main.membership": ("rose", "sway"),
    "main.how_it_works": ("rose", "sway"),
    "main.start": ("blossom", "sway"),
    "main.install_app": ("blossom", "sway"),
    "main.guide": ("blossom", "still"),
    "main.referral": ("blossom", "sway"),
    "member.founding": ("rose", "sway"),
    "member.dashboard": ("blossom", "sway"),
    "member.directory": ("oleander", "sway"),
    "member.person": ("oleander", "sway"),
    "programs.index": ("blossom", "sway"),
    "programs.detail": ("blossom", "sway"),
    "events.index": ("oleander", "sway"),
    "community.index": ("oleander", "sway"),
    "events.detail": ("oleander", "sway"),
    "auth.profile": ("oleander", "sway"),
    "auth.reset_request": ("oleander", "sway"),
    "auth.reset_token": ("oleander", "sway"),
    "auth.google_complete": ("oleander", "sway"),
}

# Pages that stay plain: printable certificates.
_PLAIN = {"member.certificate", "courses.certificate"}

# Admin tools share the member theme: calm sway, the art rotating between pages.
_ADMIN_ART = ("rose", "oleander", "blossom")

# Any other member-facing page still gets a calm background.
_DEFAULT = ("blossom", "sway")


def decor_for(endpoint):
    """Return (art, motion) for a page, or (None, None) for no decoration."""
    if not endpoint or endpoint in _PLAIN:
        return None, None
    if endpoint.startswith("admin."):
        if endpoint == "admin.dashboard":
            return "blossom", "sway"
        return _ADMIN_ART[sum(map(ord, endpoint)) % len(_ADMIN_ART)], "sway"
    return PAGES.get(endpoint, _DEFAULT)
