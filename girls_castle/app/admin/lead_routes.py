"""Admin > Members > Leads (app/leads.py): who wants the next course, writing to each one on Telegram, where members come
from, and the links to post."""
from flask import abort, flash, redirect, render_template, request, url_for

from .. import leads
from ..contact import handle, trainer_contact_url
from ..decorators import role_required
from ..extensions import db
from ..i18n import translate as t
from ..models import SUPER_ADMIN, ADMIN, User
from ..models.base import utcnow
from ..placement.level import cefr_of
from .routes import bp, _confirm

SHOW = ("new", "done", "all")       # not contacted yet | contacted | everyone


def _filters(args):
    show = args.get("show")
    return {"show": show if show in SHOW else "new", "tested": 1 if args.get("tested") == "1" else None}


@bp.route("/leads")
@role_required(SUPER_ADMIN, ADMIN)
def leads_page():
    week, total = dict(leads.by_source(7)), leads.by_source()
    links = [(key, [(src, url_for(page, ref=src, _external=True)) for src in leads.LINKS])
             for key, page in (("lead.links_join", "auth.register"), ("lead.links_level", "level.test"),
                               ("guide.nav", "main.guide"))]
    f, members = _filters(request.args), leads.interested()
    tests = leads.last_tests(members)
    if f["tested"]:
        members = [u for u in members if u.id in tests]
    groups = {"new": [u for u in members if not leads.contacted(u.profile)],
              "done": [u for u in members if leads.contacted(u.profile)], "all": members}
    rows = []
    for u in groups[f["show"]]:
        a = tests.get(u.id)
        cefr = cefr_of(a) if a else None
        course_level = (a.confirmed_level or a.suggested_level) if a else None
        lang = u.preferred_language if u.preferred_language in ("ar", "en") else None
        said = cefr or (t(f"level.{course_level}", lang) if a else None)
        rows.append({"u": u, "test": a, "level": cefr or (t(f"level.{course_level}") if a else None),
                     "chat": leads.message_link(u, said), "contacted": leads.contacted(u.profile)})
    url = trainer_contact_url()
    return render_template("admin/leads.html", rows=rows, f=f, counts={k: len(v) for k, v in groups.items()},
                           teacher=url, teacher_handle=handle(url), total=total, week=week, links=links)


@bp.route("/leads/<int:user_id>/contacted", methods=["POST"])
@role_required(SUPER_ADMIN, ADMIN)
def lead_contacted(user_id):
    """The team wrote to her (or takes the mark back)."""
    _confirm()
    u = db.get_or_404(User, user_id)
    if u.profile is None:
        abort(404)
    off = bool(request.form.get("off"))
    u.profile.lead_contacted_at = None if off else utcnow()
    db.session.commit()
    flash(t("lead.unmarked" if off else "lead.marked", name=u.first_name), "success")
    return redirect(url_for("admin.leads_page", **_filters(request.args)) + "#interested")
