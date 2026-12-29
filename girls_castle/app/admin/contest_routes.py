"""Admin: the course contest (Tower 1, مسابقة الكورس) and the weekly contest (Tower 2, مسابقة الأسبوع).
See app/contest.py for the conditions.

Tower 1: the students of a batch by course points; the platform only accepts the one with the most points, and one
winner per batch.

Tower 2: /admin/contest shows, for a week (Sunday to Saturday), every member with what the platform could check: the
week's exercises / challenges finished and when (the first to finish is first), and the live sessions attended on
time. The admin confirms the two conditions only a trainer can judge (careful work, taking part in the sessions),
picks 1 to 3 winners and the platform issues each one a 20% discount code, notifies her, and puts the discount on
her seat request so the team charges 80% when confirming the (manual) payment.
"""
from datetime import date, timedelta

from flask import render_template, request, redirect, url_for, flash, abort
from flask_login import current_user

from .. import contest
from ..decorators import role_required
from ..extensions import db
from ..forms import ConfirmForm
from ..i18n import translate as t
from ..models import Batch, ContestAward, SUPER_ADMIN, ADMIN
from .routes import bp, _confirm


@bp.app_context_processor
def _contest_helpers():
    # used by partials/_contest_banner.html (Towers 1 and 2) and the course pages
    return {"contest_banner": contest.banner, "my_discounts": contest.my_discounts, "seat_discount": contest.on_enrollment}


def _sunday(value):
    try:
        return contest.week_start(date.fromisoformat(value))
    except (TypeError, ValueError):
        return contest.week_start()


def _batches():
    return (Batch.query.filter(Batch.status.in_(("running", "open", "upcoming", "completed")))
            .order_by(Batch.start_date.desc()).all())


@bp.route("/contest")
@role_required(SUPER_ADMIN, ADMIN)
def contest_week():
    tower = 2 if request.args.get("tower") == "2" else 1
    sunday = _sunday(request.args.get("week"))
    batches = _batches()
    batch = None
    if tower == 1:
        bid = request.args.get("batch", type=int)
        batch = next((b for b in batches if b.id == bid), None) or next(
            (b for b in batches if b.status == "running"), None) or (batches[0] if batches else None)
    # Tower 1 = the course contest (the whole batch); Tower 2 = the weekly contest on the free challenges
    week = (contest.course_contest(batch) if batch else None) if tower == 1 else contest.challenges_week(sunday)
    awards = ContestAward.query.order_by(ContestAward.created_at.desc()).limit(60).all()
    won = ({a.user_id for a in contest.batch_winners(batch)} if batch else set()) if tower == 1 else \
        {a.user_id for a in contest.winners(2, sunday)}
    return render_template("admin/contest.html", tower=tower, sunday=sunday, batches=batches, batch=batch, week=week,
                           awards=awards, won=won, prev=sunday - timedelta(days=7), end=sunday + timedelta(days=6), next=sunday + timedelta(days=7),
                           max_winners=contest.MAX_WINNERS[tower], pct=contest.DISCOUNT_PERCENT, confirm=ConfirmForm(),
                           on_time=contest.ON_TIME_MINUTES)


@bp.route("/contest/award", methods=["POST"])
@role_required(SUPER_ADMIN, ADMIN)
def contest_award():
    _confirm()
    tower = 2 if request.form.get("tower") == "2" else 1
    sunday = _sunday(request.form.get("week"))
    batch = db.session.get(Batch, request.form.get("batch", type=int) or 0) if tower == 1 else None
    if tower == 1 and batch is None:
        abort(400)
    back = url_for("admin.contest_week", tower=tower, week=sunday.isoformat(), batch=batch.id if batch else None)
    ids = [int(x) for x in request.form.getlist("winner") if x.isdigit()]
    if not ids:
        flash(t("contest.pick_one"), "error")
        return redirect(back)
    if len(ids) > contest.MAX_WINNERS[tower]:
        flash(t("contest.one_winner") if tower == 1 else t("contest.too_many", n=contest.MAX_WINNERS[tower]), "error")
        return redirect(back)
    if tower == 2 and request.form.get("judged") != "y":
        flash(t("contest.confirm_needed"), "error")
        return redirect(back)
    week = contest.course_contest(batch) if tower == 1 else contest.challenges_week(sunday, ids)
    allowed = {r["user"].id for r in week["rows"]}
    if not set(ids) <= allowed:       # only students of this batch / this week's challenges can win
        abort(400)
    if tower == 1:
        sunday = contest.contest_key(batch)
        if contest.batch_winners(batch):                                       # one winner per course
            flash(t("contest.one_winner"), "error")
            return redirect(back)
        if next(r for r in week["rows"] if r["user"].id == ids[0])["place"] != 1:
            flash(t("contest.not_top"), "error")
            return redirect(back)
    new = contest.award(tower, sunday, ids, current_user, batch=batch)
    db.session.commit()
    flash(t("contest.awarded", n=len(new)) if new else t("contest.already"), "success" if new else "info")
    return redirect(back)


@bp.route("/contest/award/<int:award_id>/cancel", methods=["POST"])
@role_required(SUPER_ADMIN, ADMIN)
def contest_cancel(award_id):
    _confirm()
    a = db.get_or_404(ContestAward, award_id)
    contest.cancel(a)
    db.session.commit()
    flash(t("flash.saved"), "success")
    back = request.form.get("next") or ""
    return redirect(back if back.startswith("/admin/contest") else url_for("admin.contest_week"))
