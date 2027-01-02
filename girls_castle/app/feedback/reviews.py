"""Testimonials: what she agreed to, what the admins decide, and the only query the public pages may use."""
from sqlalchemy.orm import joinedload

from flask import url_for

from ..extensions import db
from ..i18n import translate
from ..models import CourseReview, CourseReviewLog, Enrollment, PAID_ENROLLMENT, REVIEW_NAMES, REVIEW_PLACES
from ..models.base import utcnow
from ..services import notify
from . import service

BODY_MIN, BODY_MAX = 15, 900


class Refused(Exception):
    """An action the rules do not allow; the message is a translation key."""


def log(review, actor_id, action, before=None, after=None, note=None):
    db.session.add(CourseReviewLog(review=review, actor_id=actor_id, action=action, before=before, after=after,
                                   note=(note or "").strip()[:300] or None))


def read(form, user):
    """(values, {field: problem}) of her form."""
    def text(name, size):
        return (form.get(name) or "").strip()[:size] or None
    photo = user.profile.avatar_photo if user.profile else None
    rating = form.get("rating", type=int)
    v = {"body": text("body", BODY_MAX), "benefit": text("benefit", 400), "recommend_why": text("recommend_why", 400),
         "recommend": {"yes": True, "no": False}.get(form.get("recommend")), "rating": rating if rating in range(1, 6) else None,
         "name_mode": form.get("name_mode") if form.get("name_mode") in REVIEW_NAMES else None, "alias": text("alias", 40),
         "places": ",".join(p for p in REVIEW_PLACES if p in form.getlist("places"))}
    v["show_rating"] = bool(form.get("show_rating")) and v["rating"] is not None
    v["use_photo"] = bool(form.get("use_photo") and photo and v["name_mode"] == "first")
    v["photo_version"] = photo if v["use_photo"] else None
    if v["name_mode"] != "alias":
        v["alias"] = None
    errors = {}
    if len(v["body"] or "") < BODY_MIN:
        errors["body"] = "crv.err_body"
    if v["recommend"] is None:
        errors["recommend"] = "cfb.err_choose"
    if v["name_mode"] is None:
        errors["name_mode"] = "cfb.err_choose"
    elif v["name_mode"] == "alias" and not v["alias"]:
        errors["name_mode"] = "crv.err_alias"
    if not v["places"]:
        errors["places"] = "crv.err_places"
    if not form.get("consent"):
        errors["consent"] = "crv.err_consent"
    return v, errors


def send(user, batch, values):
    """Save her testimonial with her consent. Any new version waits for the admins again, and an edited excerpt of
    the old text is dropped."""
    r = CourseReview.query.filter_by(user_id=user.id, batch_id=batch.id).first()
    if r is None:
        r = CourseReview(user_id=user.id, batch_id=batch.id, program_id=batch.program_id)
        db.session.add(r)
    for k, v in values.items():
        setattr(r, k, v)
    r.consent_at, r.consent_withdrawn_at, r.consent_text = utcnow(), None, translate("crv.consent")
    r.status, r.excerpt, r.reviewed_by_id, r.reviewed_at = "pending", None, None, None
    log(r, user.id, "sent", after=r.body, note=r.places)
    db.session.flush()
    notify(user.id, "notif.crv_sent", url_for("member.course_review", batch_id=batch.id),
           program=batch.program.name_en, program_ar=batch.program.name_ar)
    for uid in service.admins():
        service.notify_once(uid, "notif.crv_waiting", url_for("admin.course_reviews", status="pending"), batch)
    return r


def withdraw(review, actor_id):
    """She takes her consent back: gone from every page at once. The row stays as proof of what was agreed and when."""
    review.status, review.consent_withdrawn_at = "hidden", utcnow()
    log(review, actor_id, "withdrawn")


def verified(review):
    """She really holds a confirmed seat in that batch, and she finished the course (or has an admin's exception)."""
    seat = Enrollment.query.filter(Enrollment.user_id == review.user_id, Enrollment.batch_id == review.batch_id,
                                   Enrollment.status.in_(PAID_ENROLLMENT)).first()
    return seat is not None and (review.user_id in service.eligible_ids(review.batch) or bool(service.sent(review.user_id, review.batch_id))
                                 or bool(service.sent(review.user_id, review.batch_id, "week")))


ACTIONS = {"approve": "approved", "reject": "rejected", "hide": "hidden", "archive": "archived"}


def decide(review, action, admin, note=None):
    """An admin's decision. Approving needs a standing consent and a checked student."""
    new = ACTIONS[action]
    if new == "approved":
        if not review.consented:
            raise Refused("crv.no_consent")
        if not verified(review):
            raise Refused("crv.not_verified")
    if review.status == new:
        return
    review.status, review.reviewed_by_id, review.reviewed_at = new, admin.id, utcnow()
    log(review, admin.id, new, note=note)
    if new in ("approved", "rejected"):
        notify(review.user_id, f"notif.crv_{new}", url_for("member.course_review", batch_id=review.batch_id),
               program=review.program.name_en, program_ar=review.program.name_ar)


def edit_excerpt(review, text, admin, note):
    """Shorten what is shown. Her own text is never touched, and both versions and the reason go to the log."""
    text, note = (text or "").strip()[:BODY_MAX], (note or "").strip()
    if len(text) < 5 or not note:
        raise Refused("crv.err_excerpt")
    before = review.public_text
    if text == before:
        return False
    review.excerpt = None if text == review.body else text
    log(review, admin.id, "edited", before=before, after=text, note=note)
    return True


def public(place, program=None, limit=12):
    """Testimonials a visitor may see in this place ("course" or "home"): approved, and agreed for this very place."""
    q = (CourseReview.query.options(joinedload(CourseReview.user), joinedload(CourseReview.program))
         .filter(CourseReview.status == "approved", CourseReview.consent_at.isnot(None), CourseReview.consent_withdrawn_at.is_(None)))
    if program is not None:
        q = q.filter(CourseReview.program_id == program.id)
    rows = [r for r in q.order_by(CourseReview.reviewed_at.desc(), CourseReview.id.desc())
            if r.consented and place in r.place_list and r.user.is_active_account and r.program.is_published]
    return rows[:limit]


def quotes():
    """{program id: its newest published testimonial that recommends the course}, for the course cards."""
    found = {}
    for r in public("course", limit=None):
        if r.recommend:
            found.setdefault(r.program_id, r)
    return found
