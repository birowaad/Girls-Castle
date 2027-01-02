"""Her streaks (app/streak.py), alone and with a friend (app/duo.py), and the ranking by hours or points (app/ranking.py)."""
from flask import abort, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required
from sqlalchemy.exc import IntegrityError

from ..decorators import community_access_required
from ..extensions import db, limiter
from ..forms import ConfirmForm
from ..founding import in_paid_course
from ..i18n import translate as t
from ..models import DUO_LENGTHS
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
    from .. import duo
    can_rank = user.has_full_access or in_paid_course(user)
    friends = can_rank and user.has_role("member")
    return render_template("member/streak.html", duos=duo.cards(user) if friends else None,
                           to_invite=duo.friends_to_invite(user) if friends else [], cheers=duo.CHEERS, dares=duo.DARES,
                           lengths=DUO_LENGTHS, st=st, best=row, offer=restore_offer(user, st),
                           points=balance(user), confirm=ConfirmForm(),
                           can_rank=can_rank, rules={"run": MIN_RUN, "back": RETURN_DAYS, "cap": MONTH_CAP})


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
    from ..ranking import ORDERS, PERIODS, batches_for, castle, course
    batches = batches_for(current_user)
    is_member = current_user.has_role("member")
    me = current_user if is_member else None
    batch = next((b for b in batches if b.id == request.args.get("batch", type=int)), None)
    if request.args.get("batch") and not batch:
        return redirect(url_for("member.ranking"))
    period = request.args.get("period") if request.args.get("period") in PERIODS else PERIODS[0]
    by = request.args.get("by") if request.args.get("by") in ORDERS else ORDERS[0]
    everyone = current_user.is_staff or bool(batch and not is_member)       # a trainer: the students of her own batch
    return render_template("member/ranking.html", batches=batches, batch=batch, period=period, periods=PERIODS, by=by, is_member=is_member,
                           listed=opted_in(current_user), confirm=ConfirmForm(),
                           board=course(batch, me, by, everyone) if batch else castle(me, period, by, everyone))


# ---------------------------------------------------------------- with a friend (app/duo.py)
@bp.route("/streak/friends", methods=["POST"])
@community_access_required
@limiter.limit("60 per hour")
def streak_friends():
    """Everything she does with a friend: invite, answer, send a cheer or a small challenge, mark one done, leave."""
    from .. import duo as svc
    from ..models import StreakDuo, StreakNote
    if not ConfirmForm().validate_on_submit():
        abort(400)
    user, action, f = current_user._get_current_object(), request.form.get("action"), request.form
    d = None
    if action == "invite":
        done = svc.invite(user, f.get("friend", type=int), f.get("days", type=int))
        said = {"ok": "duo.f_invited", "limit": "duo.f_limit"}.get(done, "duo.f_no")
        ok = done == "ok"
    else:
        d = db.get_or_404(StreakDuo, f.get("duo", type=int))
        if user.id not in (d.inviter_id, d.friend_id):
            abort(404)
        if action in ("accept", "decline"):
            ok, said = svc.answer(d, user, action == "accept"), "duo.f_accepted" if action == "accept" else "duo.f_declined"
        elif action in ("cheer", "dare"):
            ok, said = svc.send(d, user, action, f.get("code")), "duo.f_sent"
        elif action == "done":
            n = db.get_or_404(StreakNote, f.get("note", type=int))
            ok, said = n.duo_id == d.id and svc.dare_done(n, user), "duo.f_done"
        elif action == "leave":
            svc.leave(d, user)
            ok, said = True, "duo.f_left"
        else:
            abort(400)
    try:
        db.session.commit()
    except IntegrityError:          # pressed twice
        db.session.rollback()
        ok = False
    flash(t(said if ok or action == "invite" else "duo.f_no", n=svc.MAX_OPEN), "success" if ok else "info")
    return redirect(url_for("member.streak", _anchor=f"duo-{d.id}" if d is not None and action != "leave" else "friends"))
