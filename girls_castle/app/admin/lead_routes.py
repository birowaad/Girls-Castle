"""Admin > Members > Leads (app/leads.py): who wants the next course, where members come from, and the links to post."""
from flask import render_template, url_for

from .. import leads
from ..decorators import role_required
from ..models import SUPER_ADMIN, ADMIN
from .routes import bp


@bp.route("/leads")
@role_required(SUPER_ADMIN, ADMIN)
def leads_page():
    week, total = dict(leads.by_source(7)), leads.by_source()
    links = [(key, [(src, url_for(page, ref=src, _external=True)) for src in leads.LINKS])
             for key, page in (("lead.links_join", "auth.register"), ("lead.links_level", "level.test"),
                               ("guide.nav", "main.guide"))]
    return render_template("admin/leads.html", rows=leads.interested(), total=total, week=week, links=links)
