"""Tower 1 clinic, trainer side: the problems students flagged this week, and scheduling a short specialist
grammar / pronunciation session for a batch (app/clinic.py). Trainers see their own batches and
every free-month member's problem, admins all."""
from datetime import datetime

from flask import render_template, request, redirect, url_for, flash, abort
from flask_login import current_user

from ..decorators import role_required
from ..extensions import db
from ..i18n import translate as t
from ..models import SkillRequest, SKILL_REQUEST_SKILLS, SUPER_ADMIN, ADMIN, TRAINER
from ..models.base import utcnow
from .. import clinic as svc
from .routes import bp, _confirm, _visible_batches

ALL_STAFF = (SUPER_ADMIN, ADMIN, TRAINER)


def _batches():
    return [b for b in _visible_batches() if b.status in ("open", "running")]


@bp.route("/clinic", methods=["GET", "POST"])
@role_required(*ALL_STAFF)
def clinic():
    batches = _batches()
    ids = {b.id for b in batches}
    svc.close_finished()
    if request.method == "POST":
        _confirm()
        action = request.form.get("action")
        if action == "schedule":
            batch = next((b for b in batches if b.id == request.form.get("batch", type=int)), None)
            skill = request.form.get("skill")
            try:
                starts = datetime.strptime(request.form.get("starts_at", ""), "%Y-%m-%dT%H:%M")
            except ValueError:
                starts = None
            minutes = min(max(request.form.get("minutes", type=int) or svc.CLINIC_MINUTES, 10), 120)
            if batch is None or skill not in SKILL_REQUEST_SKILLS or starts is None:
                flash(t("clinic.err_schedule"), "error")
                return redirect(url_for("admin.clinic"))
            title = (request.form.get("title") or "").strip() or t(f"clinic.default_title.{skill}")
            url = (request.form.get("meeting_url") or "").strip()
            if url and not url.startswith(("https://", "http://")):
                url = ""
            picked = request.form.getlist("req", type=int)
            if svc.needs_own_link(batch, picked, url):
                flash(t("clinic.err_guest_link"), "error")
                return redirect(url_for("admin.clinic"))
            _, n = svc.schedule(batch, skill, starts, minutes, url, title, picked, current_user)
            flash(t("clinic.scheduled", n=n), "success")
        elif action == "answer":
            req = db.get_or_404(SkillRequest, request.form.get("req_id", type=int))
            if (req.batch_id is not None and req.batch_id not in ids) or req.status != "open":
                abort(403)
            note = (request.form.get(f"note_{req.id}") or "").strip()
            if not note:
                flash(t("clinic.err_note"), "error")
            else:
                svc.answer(req, note, current_user)
                flash(t("clinic.answered"), "success")
        else:
            abort(400)
        return redirect(url_for("admin.clinic"))
    view = svc.trainer_view(batches)
    return render_template("admin/clinic.html", batches=batches, view=view, skills=SKILL_REQUEST_SKILLS,
                           stale_days=svc.STALE_DAYS, now=utcnow(), minutes=svc.CLINIC_MINUTES,
                           upcoming=svc.upcoming_clinics(list(ids)))
