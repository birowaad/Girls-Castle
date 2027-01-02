"""Admin > Programs > a course > Weekly plan: the template (which day holds which task), the batch the dates follow,
and one form per week to fill its content. Logic in app/courses/week_plan.py."""
from flask import render_template, request, abort, redirect, url_for, flash, current_app

from ..decorators import role_required
from ..extensions import db
from ..i18n import translate as t
from ..models import Program, Batch
from ..courses import week_plan as wp
from .routes import bp, _can_manage_batch, _can_manage_program, _confirm, ALL_STAFF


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
            if request.accept_mimetypes.best == "application/json":    # week-plan.js before adding a file
                from flask import jsonify
                return jsonify({"ok": True, "ids": res["ids"], "errors": [t(e) for e in res["errors"]]})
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
    from ..models import SummaryGuide
    guides = {g.lesson_id: g for g in SummaryGuide.query.filter(SummaryGuide.lesson_id.in_([ls.id for ls in have.values()]))}
    return render_template("admin/week_plan.html", program=program, plan=plan, week=week, batch=batch, have=have, guides=guides,
                           days=[d for d in days if d["slots"]], weeks=wp.overview(program, plan),
                           minutes=wp.ladder_minutes(plan, week), sat_first=wp.SAT_FIRST,
                           upload_mb=min(current_app.config["MEDIA_MAX_MB"], wp.UPLOAD_MB),
                           batches=sorted(program.batches, key=lambda b: b.start_date, reverse=True))


@bp.route("/programs/<int:program_id>/partners", methods=["GET", "POST"])
@role_required(*ALL_STAFF)
def partner_pairs(program_id):
    """One day's partner-call pairs: who talks with whom, their minutes, swapping two students, and who is left out."""
    from ..models import Lesson, LessonProgress, User
    from ..courses import partners
    program = db.get_or_404(Program, program_id)
    if not _can_manage_program(program):
        abort(403)
    batch = wp.plan_batch(program)
    if not batch:
        flash(t("wp.batch_none"), "info")
        return redirect(url_for("admin.week_plan", program_id=program.id))
    if not _can_manage_batch(batch):       # the pairs are the names of that batch's students
        abort(403)
    calls = [ls for ls in wp.planned_lessons(program) if ls.slot == "partner" and not ls.is_held()]
    calls.sort(key=lambda ls: ls.publish_at)
    ls = db.session.get(Lesson, request.values.get("lesson", type=int)) if request.values.get("lesson") else None
    if ls is None or ls not in calls:
        from ..models.base import utcnow
        now = utcnow()
        ls = next((c for c in reversed(calls) if c.publish_at <= now), calls[0] if calls else None)
    if ls is None:
        flash(t("pp.none"), "info")
        return redirect(url_for("admin.week_plan", program_id=program.id))
    if request.method == "POST":
        _confirm()
        if request.form.get("action") == "leave_out":
            n = partners.leave_out(batch, set(request.form.getlist("seat", type=int)), set(request.form.getlist("out", type=int)))
            db.session.commit()
            flash(t("pp.out_saved" if n else "pp.out_same"), "success" if n else "info")
            return redirect(url_for("admin.partner_pairs", program_id=program.id, lesson=ls.id))
        a, b = request.form.get("a", type=int), request.form.get("b", type=int)
        ok = partners.swap(ls, batch, a, b)
        db.session.commit()
        flash(t("pp.swapped" if ok else "pp.swap_bad"), "success" if ok else "error")
        return redirect(url_for("admin.partner_pairs", program_id=program.id, lesson=ls.id))
    pairs = [p for p in partners.pairs_for(ls, batch) if p.ids()]      # empty = its last student joined another pair
    if ls.is_released():
        db.session.commit()
    from ..courses.partner_away import day_moves
    moves = day_moves(ls, batch)
    missed = {u.id for m in moves for u in m["absent"]}
    looking = {m["user"].id for m in moves if m["waiting"]}
    need = (wp.load(program).get("partner_minutes") or 10) * 60
    finished = {r.user_id for r in LessonProgress.query.filter_by(lesson_id=ls.id, status="completed")}
    rows = []
    for p in pairs:
        people = []
        for uid in p.ids():
            u = db.session.get(User, uid)
            secs = partners.day_seconds(uid, ls.id, batch.id)
            idle = secs < 60 and uid not in finished
            people.append({"user": u, "minutes": secs // 60, "done": secs >= need,
                           "absent": idle and uid in missed, "looking": idle and uid in looking,
                           "other": secs < need and uid in finished})     # she pressed "Done" herself
        rows.append({"pair": p, "people": people})
    for m in moves:
        m["with"] = [x["user"] for r in rows if r["pair"].id == m["to"] for x in r["people"] if x["user"].id != m["user"].id]
        m["show"] = not m["waiting"] or any(x["looking"] for r in rows for x in r["people"] if x["user"].id == m["user"].id)
    everyone = sorted((x["user"] for r in rows for x in r["people"]), key=lambda u: (u.full_name or "").lower())
    page = render_template("admin/partner_pairs.html", program=program, batch=batch, ls=ls, calls=calls, rows=rows,
                           everyone=everyone, seats=sorted(partners.seats(batch), key=lambda s: (not s[1], (s[0].user.full_name or "").lower())),
                           need=need // 60, extend=(partners.EXTEND_MINUTES, partners.EXTENDS_MAX), limits=[partners.call_minutes(k, need // 60) for k in (2, 3)], moves=[m for m in moves if m["show"]])
    if not ls.is_released():
        db.session.rollback()      # a look at a coming day saves nothing: until it opens it follows the week's pairs
    return page
