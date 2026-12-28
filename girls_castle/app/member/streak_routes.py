"""Her streaks (app/streak.py) and the castle points ranking (app/ranking.py)."""
from flask import abort, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required
from sqlalchemy.exc import IntegrityError

from ..decorators import community_access_required
from ..extensions import db, limiter
from ..forms import ConfirmForm
from ..founding import in_paid_course
from ..i18n import translate as t
from ..points import balance
from ..streak import KINDS, MIN_RUN, MONTH_CAP, RETURN_DAYS, days_word, restore, restore_offer, seen, state, update
from .routes import bp


@bp.route("/streak", methods=["GET", "POST"])
@login_required
@limiter.limit("20 per hour", methods=["POST"])
def streak():
    user = current_user._get_current_object()
    if request.method == "POST":
        if not ConfirmForm().validate_on_submit():
            abort(400)
        try:
            done, offer = restore(user)
            db.session.commit()
        except IntegrityError:          # pressed twice: the first press did it and paid
            db.session.rollback()
            return redirect(url_for("member.streak"))
        if done == "ok":
            flash(t("streak.restored", n=days_word(max(state(user)[k]["n"] for k in offer["kinds"]))), "success")
        else:
            flash(t("streak.restore_short", need=offer["cost"]) if done == "short" else t("streak.restore_none"), "info")
        return redirect(url_for("member.streak"))
    st = state(user)
    row = update(user, st)
    db.session.commit()
    return render_template("member/streak.html", st=st, best=row, offer=restore_offer(user, st),
                           points=balance(user), confirm=ConfirmForm(),
                           can_rank=user.has_full_access or in_paid_course(user), rules={"run": MIN_RUN, "back": RETURN_DAYS, "cap": MONTH_CAP})


@bp.route("/streak/seen", methods=["POST"])
@login_required
def streak_seen():
    """The celebration window opened on her screen."""
    if request.form.get("kind") not in KINDS:
        abort(400)
    seen(current_user, request.form["kind"])
    db.session.commit()
    return "", 204


@bp.route("/ranking")
@community_access_required
def ranking():
    from ..honor import opted_in
    from ..ranking import batches_for, castle, course
    batches = batches_for(current_user)
    is_member = current_user.has_role("member")
    me = current_user if is_member else None
    batch = next((b for b in batches if b.id == request.args.get("batch", type=int)), None)
    if request.args.get("batch") and not batch:
        return redirect(url_for("member.ranking"))
    period = "all" if request.args.get("period") == "all" else "month"
    return render_template("member/ranking.html", batches=batches, batch=batch, period=period, is_member=is_member,
                           listed=opted_in(current_user), confirm=ConfirmForm(),
                           board=course(batch, me) if batch else castle(me, period))
