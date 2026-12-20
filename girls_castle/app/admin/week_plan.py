"""Admin > Programs > a course > Weekly plan: the template (which day holds which task), the batch the dates follow,
and one form per week to fill its content. Logic in app/courses/week_plan.py."""
from flask import render_template, request, abort, redirect, url_for, flash

from ..decorators import role_required
from ..extensions import db
from ..i18n import translate as t
from ..models import Program, Batch
from ..courses import week_plan as wp
from .routes import bp, _can_manage_program, _confirm, ALL_STAFF


@bp.route("/programs/<int:program_id>/weeks", methods=["GET", "POST"])
@role_required(*ALL_STAFF)
def week_plan(program_id):
    program = db.get_or_404(Program, program_id)
    if not _can_manage_program(program):
        abort(403)
    week = request.args.get("week", type=int) or request.form.get("week", type=int)
    if request.method == "POST":
        _confirm()
        action = request.form.get("action")
        if action == "template":
            errors = wp.update_template(program, request.form)
            for e in errors:
                flash(t(e), "error")
            if not errors:
                batch = wp.plan_batch(program)
                if batch:
                    wp.apply_dates(program, batch)
                db.session.commit()
                flash(t("wp.template_saved"), "success")
            return redirect(url_for("admin.week_plan", program_id=program.id, week=week) + "#template")
        if action == "batch":
            batch = db.session.get(Batch, request.form.get("batch_id", type=int))
            if not batch or batch.program_id != program.id:
                abort(404)
            plan = wp.load(program)
            plan["batch_id"] = batch.id
            wp.store(program, plan)
            n = wp.apply_dates(program, batch)
            db.session.commit()
            flash(t("wp.batch_applied", n=n, name=batch.name), "success")
            return redirect(url_for("admin.week_plan", program_id=program.id, week=week))
        if action == "week" and week and 1 <= week <= wp.MAX_WEEKS:
            res = wp.save_week(program, week, request.form)
            db.session.commit()
            for e in res["errors"]:
                flash(t(e), "error")
            flash(t("wp.week_saved", n=week, count=res["saved"]), "success")
            return redirect(url_for("admin.week_plan", program_id=program.id, week=week))
        abort(400)
    plan = wp.load(program)
    week = max(1, min(plan["weeks"], week or wp.today_week(program)))
    batch = wp.plan_batch(program, plan)
    have = wp.week_lessons(program, week)
    days = [{"weekday": d, "slots": wp.day_slots(plan, d),
             "date": wp.slot_day(batch.start_date, week, d) if batch else None} for d in wp.SAT_FIRST]
    return render_template("admin/week_plan.html", program=program, plan=plan, week=week, batch=batch, have=have,
                           days=[d for d in days if d["slots"]], weeks=wp.overview(program, plan),
                           minutes=wp.ladder_minutes(plan, week), sat_first=wp.SAT_FIRST,
                           batches=sorted(program.batches, key=lambda b: b.start_date, reverse=True))
