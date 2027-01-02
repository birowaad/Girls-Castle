import csv
import io

from flask import Blueprint, render_template, request, redirect, url_for, flash, abort, Response, current_app, jsonify
from flask_login import current_user

from ..decorators import role_required
from ..extensions import db, limiter
from ..forms import (ProgramForm, BatchForm, SessionForm, ResourceForm, TopicForm, FeedbackForm,
                     RoleForm, InstructorForm, ConfirmForm)
from ..i18n import translate as t, get_locale
from ..leads import source_name
from ..models import (User, Role, Program, Batch, Enrollment, Instructor, Session, Attendance, LearningResource,
                      DiscussionTopic, Post, Comment, Report, Feedback, Certificate,
                      ATTENDANCE_STATUSES, SUPER_ADMIN, ADMIN, TRAINER, TaskHelpRequest)
from ..models.base import utcnow
from ..services import platform_stats, notify, notify_batch, award, new_certificate_code, check_achievements
from ..uploads import save_upload
from ..storage import collect_keys, delete_keys

bp = Blueprint("admin", __name__)
STAFF = (SUPER_ADMIN, ADMIN)
ALL_STAFF = (SUPER_ADMIN, ADMIN, TRAINER)
SEAT_STATUSES = ("pending", "active", "completed")      # a cancelled seat is not her student any more


def _can_manage_batch(batch):
    if current_user.has_role(*STAFF):
        return True
    return current_user.has_role(TRAINER) and batch.instructor and batch.instructor.user_id == current_user.id


def _require_batch(batch_id):
    batch = db.get_or_404(Batch, batch_id)
    if not _can_manage_batch(batch):
        abort(403)
    return batch


def _visible_batches():
    q = Batch.query.order_by(Batch.start_date.desc())
    if current_user.has_role(*STAFF):
        return q.all()
    return q.join(Instructor).filter(Instructor.user_id == current_user.id).all()


def _own_batches(program):
    """This course's batches that the signed-in user may open: all of them for admins, a trainer's own for her."""
    return [b for b in program.batches if _can_manage_batch(b)]


def _own_students(program=None, statuses=SEAT_STATUSES):
    """Whose work a trainer may see: the ids of the students in her own batches (of this course, or of all of them).
    None = no limit: the admins, and a free course, which members join without a batch."""
    if current_user.has_role(*STAFF) or (program is not None and program.is_free):
        return None
    q = (db.session.query(Enrollment.user_id).join(Batch, Batch.id == Enrollment.batch_id)
         .join(Instructor, Instructor.id == Batch.instructor_id)
         .filter(Instructor.user_id == current_user.id, Enrollment.status.in_(statuses)))
    if program is not None:
        q = q.filter(Batch.program_id == program.id)
    return {uid for (uid,) in q}


def _can_see_work(program, user_id):
    """May she see, mark or delete what this student sent in this course? Teaching the course is not enough: a trainer
    of another batch of it does not see her."""
    if not _can_manage_program(program):
        return False
    own = _own_students(program)
    return own is None or user_id in own


def _can_see_placement(attempt):
    own = _own_students()
    return own is None or attempt.user_id in own


def _confirm():
    if not ConfirmForm().validate_on_submit():
        abort(400)


# ---------------- dashboard ----------------
@bp.route("/")
@role_required(*ALL_STAFF)
def dashboard():
    return render_template("admin/dashboard.html", stats=platform_stats(), batches=_visible_batches()[:8],
                           reports=Report.query.filter_by(resolved=False).count(), confirm=ConfirmForm())


# ---------------- members ----------------
@bp.route("/members")
@role_required(*STAFF)
def members():
    q = request.args.get("q", "").strip()
    query = User.query.order_by(User.created_at.desc())
    if q:
        like = f"%{q}%"
        query = query.filter((User.full_name.ilike(like)) | (User.email.ilike(like)))
    return render_template("admin/members.html", users=query.limit(200).all(), q=q,
                           role_form=RoleForm(), confirm=ConfirmForm())


@bp.route("/members/<int:user_id>/toggle", methods=["POST"])
@role_required(*STAFF)
def toggle_member(user_id):
    _confirm()
    user = db.get_or_404(User, user_id)
    if user.id == current_user.id or (user.has_role(SUPER_ADMIN) and not current_user.has_role(SUPER_ADMIN)):
        abort(403)
    if user.is_active_account:
        from .member_routes import remove_block   # never switch off the last active admin
        if remove_block(user) in ("acct.block_last_admin", "acct.block_last_super"):
            abort(403)
    user.is_active_account = not user.is_active_account
    db.session.commit()
    flash(t("flash.saved"), "success")
    return redirect(url_for("admin.members"))


@bp.route("/members/<int:user_id>/role", methods=["POST"])
@role_required(SUPER_ADMIN)
def set_role(user_id):
    form = RoleForm()
    user = db.get_or_404(User, user_id)
    if form.validate_on_submit() and user.id != current_user.id:
        user.role = Role.query.filter_by(name=form.role.data).first()
        db.session.commit()
        flash(t("flash.saved"), "success")
    return redirect(url_for("admin.members"))


@bp.route("/members/<int:user_id>", methods=["GET", "POST"])
@role_required(*ALL_STAFF)
def member_detail(user_id):
    user = db.get_or_404(User, user_id)
    if not current_user.has_role(*STAFF):  # trainers: only members of their batches
        mine = {b.id for b in _visible_batches()}
        if not any(e.batch_id in mine for e in user.enrollments):
            abort(403)
    form = FeedbackForm()
    if form.validate_on_submit():
        db.session.add(Feedback(user_id=user.id, author_id=current_user.id, fluency=form.fluency.data,
                                vocabulary=form.vocabulary.data, confidence=form.confidence.data, comment=form.comment.data))
        if form.confidence.data >= 4:
            award(user.id, "speaking_confidence")
        notify(user.id, "notif.feedback", url_for("member.dashboard"))
        db.session.commit()
        flash(t("flash.saved"), "success")
        return redirect(url_for("admin.member_detail", user_id=user.id))
    return _member_page(user, form)


def _member_page(user, form=None, reset_url=None):
    feedback = Feedback.query.filter_by(user_id=user.id).order_by(Feedback.created_at.desc()).all()
    from ..achievement import today_done
    from ..cheers import recent_tasks, teaches
    from .member_routes import can_edit, remove_block
    from .recording_routes import member_recordings
    staff = current_user.has_role(*STAFF)
    return render_template("admin/member_detail.html", user=user, form=form or FeedbackForm(), feedback=feedback,
                           confirm=ConfirmForm(), reset_url=reset_url, can_reset=_can_reset(user),
                           today_list=today_done(user),
                           team_tasks=recent_tasks(user) if teaches(user) else None, recs=member_recordings(user), can_edit=staff and can_edit(user),
                           can_remove=staff and not remove_block(user))


def _can_reset(user):
    """Admins can make a password link for members and trainers; only the super admin for other admins."""
    if not current_user.has_role(*STAFF):
        return False
    return current_user.has_role(SUPER_ADMIN) or not user.has_role(SUPER_ADMIN, ADMIN)


@bp.route("/members/<int:user_id>/reset-link", methods=["POST"])
@role_required(*STAFF)
@limiter.limit("30 per hour")
def member_reset_link(user_id):
    """For members whose reset email can't arrive: a 48-hour link the team sends her on Telegram."""
    _confirm()
    user = db.get_or_404(User, user_id)
    if not _can_reset(user):
        abort(403)
    from ..auth.routes import reset_link
    current_app.logger.info("Reset link for user %s made by %s", user.id, current_user.id)
    return _member_page(user, reset_url=reset_link(user, by_team=True))


# ---------------- programs ----------------
@bp.route("/programs")
@role_required(*STAFF)
def programs():
    return render_template("admin/programs.html", programs=Program.query.order_by(Program.sort_order).all(),
                           confirm=ConfirmForm())


@bp.route("/programs/new", methods=["GET", "POST"])
@bp.route("/programs/<int:program_id>/edit", methods=["GET", "POST"])
@role_required(*STAFF)
def program_form(program_id=None):
    program = db.get_or_404(Program, program_id) if program_id else Program(tower=1)
    form = ProgramForm(obj=program)
    if request.method == "GET" and program_id:
        form.levels.data = program.level_list()
    if form.validate_on_submit():
        clash = Program.query.filter(Program.slug == form.slug.data, Program.id != (program.id or 0)).first()
        if clash:
            flash(t("flash.slug_taken"), "error")
        else:
            levels = form.levels.data
            form.populate_obj(program)
            program.levels = ",".join(levels)
            db.session.add(program)
            db.session.commit()
            flash(t("flash.saved"), "success")
            return redirect(url_for("admin.programs"))
    return render_template("admin/form.html", form=form, title=t("admin.program"), back=url_for("admin.programs"))


# ---------------- instructors ----------------
@bp.route("/instructors", methods=["GET", "POST"])
@role_required(*STAFF)
def instructors():
    form = InstructorForm()
    if form.validate_on_submit():
        ins = Instructor(display_name=form.display_name.data, bio_en=form.bio_en.data, bio_ar=form.bio_ar.data)
        if form.user_email.data:
            user = User.query.filter_by(email=form.user_email.data.strip().lower()).first()
            if not user:
                flash(t("flash.user_not_found"), "error")
                return redirect(url_for("admin.instructors"))
            ins.user = user
            if user.has_role("member"):
                user.role = Role.query.filter_by(name=TRAINER).first()
        db.session.add(ins)
        db.session.commit()
        flash(t("flash.saved"), "success")
        return redirect(url_for("admin.instructors"))
    return render_template("admin/instructors.html", form=form, instructors=Instructor.query.all())


# ---------------- batches ----------------
def _batch_choices(form):
    lang = get_locale()
    form.program_id.choices = [(p.id, p.t("name", lang)) for p in Program.query.order_by(Program.sort_order)]
    form.instructor_id.choices = [(0, "—")] + [(i.id, i.display_name) for i in Instructor.query.all()]


@bp.route("/batches")
@role_required(*ALL_STAFF)
def batches():
    return render_template("admin/batches.html", batches=_visible_batches())


@bp.route("/follow-up")
@role_required(*ALL_STAFF)
def follow_up():
    """Absence follow-up: every student of a running batch, coloured by days away, with her Telegram."""
    from ..telegram import absence, bot, task_nudges
    batch_id = request.args.get("batch", type=int)
    batches = [b for b in _visible_batches() if b.status in ("open", "running")]
    shown = [b for b in batches if b.id == batch_id] if batch_id else batches
    rows = absence.follow_up_rows(shown)
    counts = {lv: sum(1 for r in rows if r["level"] == lv) for lv in ("ok", "watch", "worry", "alert")}
    return render_template("admin/follow_up.html", rows=rows, batches=batches, batch_id=batch_id, counts=counts,
                           unlinked=sum(1 for r in rows if not r["linked"]), bot_on=bot.enabled(),
                           steps=absence.STEPS, help_requests=task_nudges.open_requests(shown))


@bp.route("/follow-up/help/<int:req_id>/done", methods=["POST"])
@role_required(*ALL_STAFF)
def task_help_done(req_id):
    """The trainer or an admin contacted the student who asked for help."""
    _confirm()
    req = db.get_or_404(TaskHelpRequest, req_id)
    if req.batch_id not in {b.id for b in _visible_batches()}:
        abort(403)
    if req.status == "open":
        req.status, req.done_at, req.handled_by_id = "done", utcnow(), current_user.id
        db.session.commit()
    flash(t("fu.help_closed"), "success")
    return redirect(url_for("admin.follow_up") + "#help")


@bp.route("/batches/new", methods=["GET", "POST"])
@bp.route("/batches/<int:batch_id>/edit", methods=["GET", "POST"])
@role_required(*STAFF)
def batch_form(batch_id=None):
    batch = db.get_or_404(Batch, batch_id) if batch_id else Batch()
    form = BatchForm(obj=batch)
    form._enrolled = batch.active_count() if batch_id else 0
    _batch_choices(form)
    if request.method == "GET" and request.args.get("program"):
        form.program_id.data = request.args.get("program", type=int)
    if form.validate_on_submit():
        clash = Batch.query.filter(Batch.program_id == form.program_id.data, Batch.name == form.name.data,
                                   Batch.id != (batch.id or 0)).first()
        if clash:
            flash(t("flash.batch_name_taken"), "error")
        else:
            form.populate_obj(batch)
            batch.instructor_id = form.instructor_id.data or None
            batch.discount_percent = form.discount_percent.data or 0
            for e in batch.enrollments:      # members already waiting to pay get the new offer too
                if e.status == "pending":
                    batch.give_offer(e)
            db.session.add(batch)
            db.session.commit()
            flash(t("flash.saved"), "success")
            return redirect(url_for("admin.batch_detail", batch_id=batch.id))
    return render_template("admin/form.html", form=form, title=t("admin.batch"), back=url_for("admin.batches"))


@bp.route("/batches/<int:batch_id>")
@role_required(*ALL_STAFF)
def batch_detail(batch_id):
    batch = _require_batch(batch_id)
    certs = {c.user_id for c in Certificate.query.filter_by(batch_id=batch.id)}
    return render_template("admin/batch_detail.html", batch=batch, confirm=ConfirmForm(), certs=certs)


@bp.route("/enrollments/<int:enrollment_id>/<status>", methods=["POST"])
@role_required(*ALL_STAFF)
def set_enrollment(enrollment_id, status):
    _confirm()
    e = db.get_or_404(Enrollment, enrollment_id)
    _require_batch(e.batch_id)
    if status not in ("active", "withdrawn", "completed"):
        abort(400)
    e.status = status
    from ..contest import enrollment_changed
    enrollment_changed(e)      # a contest discount on this seat: used once paid, back to her if withdrawn
    if status == "active":
        notify(e.user_id, "notif.enrollment_active", url_for("member.dashboard"),
               program=e.batch.program.name_en, program_ar=e.batch.program.name_ar, batch=e.batch.name)
    db.session.commit()
    flash(t("flash.saved"), "success")
    return redirect(url_for("admin.batch_detail", batch_id=e.batch_id))


@bp.route("/batches/<int:batch_id>/certificate/<int:user_id>", methods=["POST"])
@role_required(*STAFF)
def issue_certificate(batch_id, user_id):
    _confirm()
    batch = db.get_or_404(Batch, batch_id)
    if not Enrollment.query.filter_by(batch_id=batch.id, user_id=user_id).first():
        abort(400)
    if not Certificate.query.filter_by(batch_id=batch.id, user_id=user_id).first():
        u = db.session.get(User, user_id)
        cert = Certificate(user_id=user_id, batch_id=batch.id, program_id=batch.program_id, code=new_certificate_code(),
                           issued_by_id=current_user.id, name=u.full_name.replace("(sample)", "").strip(),
                           level=u.profile.english_level if u.profile else None)
        from ..services import certificate_trainer
        signer = certificate_trainer(program=batch.program, batch=batch, issued_by=current_user)
        cert.signer_id = signer.id if signer else None
        db.session.add(cert)
        notify(user_id, "notif.certificate", url_for("main.verify_certificate", code=cert.code),
               program=batch.program.name_en, program_ar=batch.program.name_ar)
        db.session.commit()
        flash(t("flash.certificate_issued"), "success")
    return redirect(url_for("admin.batch_detail", batch_id=batch.id))


# ---------------- sessions & attendance ----------------
@bp.route("/batches/<int:batch_id>/sessions/new", methods=["GET", "POST"])
@bp.route("/sessions/<int:session_id>/edit", methods=["GET", "POST"])
@role_required(*ALL_STAFF)
def session_form(batch_id=None, session_id=None):
    sess = db.get_or_404(Session, session_id) if session_id else Session(batch_id=batch_id)
    batch = _require_batch(sess.batch_id)
    form = SessionForm(obj=sess)
    if request.method == "GET" and not session_id:
        form.meeting_url.data = batch.meeting_url
    if form.validate_on_submit():
        try:
            stored = save_upload(form.materials.data)
        except ValueError:
            flash(t("v.file_type"), "error")
            return redirect(request.url)
        is_new = sess.id is None
        form.materials.data = None
        form.populate_obj(sess)
        if stored:
            sess.materials_path = stored
        db.session.add(sess)
        db.session.flush()
        if form.notify_members.data:
            notify_batch(batch, "notif.session_new" if is_new else "notif.session_updated",
                         url_for("member.dashboard"), title=sess.title,
                         date=sess.starts_at.strftime("%Y-%m-%d %H:%M"))
        db.session.commit()
        flash(t("flash.saved"), "success")
        return redirect(url_for("admin.batch_detail", batch_id=batch.id))
    return render_template("admin/form.html", form=form, title=f"{t('admin.session')} · {batch.name}",
                           back=url_for("admin.batch_detail", batch_id=batch.id), multipart=True)


@bp.route("/sessions/<int:session_id>/attendance", methods=["GET", "POST"])
@role_required(*ALL_STAFF)
def attendance(session_id):
    sess = db.get_or_404(Session, session_id)
    batch = _require_batch(sess.batch_id)
    enrolled = [e for e in batch.enrollments if e.status in ("pending", "active", "completed")]
    current = {a.user_id: a for a in sess.attendance}
    if request.method == "POST":
        _confirm()
        for e in enrolled:
            status = request.form.get(f"status_{e.user_id}")
            if status not in ATTENDANCE_STATUSES:
                continue
            rec = current.get(e.user_id) or Attendance(session_id=sess.id, user_id=e.user_id)
            rec.status, rec.recorded_by_id = status, current_user.id
            db.session.add(rec)
        db.session.flush()
        for e in enrolled:
            check_achievements(e.user)
        db.session.commit()
        flash(t("flash.attendance_saved"), "success")
        return redirect(url_for("admin.batch_detail", batch_id=batch.id))
    return render_template("admin/attendance.html", sess=sess, batch=batch, enrolled=enrolled, current=current,
                           statuses=ATTENDANCE_STATUSES, confirm=ConfirmForm())


# ---------------- learning resources ----------------
@bp.route("/resources", methods=["GET", "POST"])
@role_required(*ALL_STAFF)
def resources():
    form = ResourceForm()
    lang = get_locale()
    form.program_id.choices = [(0, t("learning.all_members"))] + [(p.id, p.t("name", lang)) for p in Program.query.order_by(Program.sort_order)]
    if form.validate_on_submit():
        try:
            stored = save_upload(form.file.data)
        except ValueError:
            flash(t("v.file_type"), "error")
            return redirect(url_for("admin.resources"))
        res = LearningResource(category=form.category.data, title_en=form.title_en.data, title_ar=form.title_ar.data,
                               description_en=form.description_en.data, description_ar=form.description_ar.data,
                               program_id=form.program_id.data or None, external_url=form.external_url.data or None,
                               file_path=stored, uploaded_by_id=current_user.id)
        db.session.add(res)
        db.session.commit()
        flash(t("flash.saved"), "success")
        return redirect(url_for("admin.resources"))
    return render_template("admin/resources.html", form=form,
                           resources=LearningResource.query.order_by(LearningResource.created_at.desc()).all(),
                           confirm=ConfirmForm())


@bp.route("/resources/<int:resource_id>/delete", methods=["POST"])
@role_required(*STAFF)
def delete_resource(resource_id):
    _confirm()
    db.session.delete(db.get_or_404(LearningResource, resource_id))
    db.session.commit()
    flash(t("flash.deleted"), "info")
    return redirect(url_for("admin.resources"))


# ---------------- community & moderation ----------------
@bp.route("/community", methods=["GET", "POST"])
@role_required(*STAFF)
def community():
    form = TopicForm()
    if form.validate_on_submit():
        topic = DiscussionTopic(created_by_id=current_user.id)
        form.populate_obj(topic)
        db.session.add(topic)
        db.session.flush()      # the notification links to the announcement itself
        if topic.kind == "announcement":
            for u in User.query.filter_by(is_active_account=True):
                notify(u.id, "notif.announcement", url_for("community.topic", topic_id=topic.id), title=topic.title_en, title_ar=topic.title_ar)
        db.session.commit()
        flash(t("flash.saved"), "success")
        return redirect(url_for("admin.community"))
    reports = Report.query.filter_by(resolved=False).order_by(Report.created_at).all()
    topics = DiscussionTopic.query.order_by(DiscussionTopic.created_at.desc()).all()
    return render_template("admin/community.html", form=form, reports=reports, topics=topics, confirm=ConfirmForm())


@bp.route("/reports/<int:report_id>/<action>", methods=["POST"])
@role_required(*STAFF)
def handle_report(report_id, action):
    _confirm()
    rep = db.get_or_404(Report, report_id)
    if action == "hide":
        if rep.target:
            rep.target.is_hidden = True
    elif action != "dismiss":
        abort(400)
    rep.resolved = True
    db.session.commit()
    flash(t("flash.saved"), "success")
    return redirect(url_for("admin.community"))


@bp.route("/topics/<int:topic_id>/toggle", methods=["POST"])
@role_required(*STAFF)
def toggle_topic(topic_id):
    _confirm()
    topic = db.get_or_404(DiscussionTopic, topic_id)
    topic.is_published = not topic.is_published
    db.session.commit()
    return redirect(url_for("admin.community"))


# ---------------- full backup ----------------
@bp.route("/backup", methods=["POST"])
@role_required(SUPER_ADMIN)
@limiter.limit("6 per hour")
def backup():
    """Super admins download every table as one file, so the data can move to a new database."""
    import tempfile
    from flask import send_file
    from ..backup import export_data
    from ..models.base import utcnow
    form = ConfirmForm()
    if not form.validate_on_submit():
        abort(400)
    tmp = tempfile.TemporaryFile()
    counts = export_data(tmp)
    tmp.seek(0)
    current_app.logger.info("BACKUP: user %s downloaded a full backup (%s rows)", current_user.id, sum(counts.values()))
    name = f"girls-castle-backup-{utcnow().strftime('%Y-%m-%d-%H%M')}.jsonl.gz"
    resp = send_file(tmp, mimetype="application/gzip", as_attachment=True, download_name=name, max_age=0)
    resp.headers["Cache-Control"] = "no-store"
    return resp


# ---------------- reports (CSV) ----------------
@bp.route("/reports/<kind>.csv")
@role_required(*STAFF)
def export(kind):
    out = io.StringIO()
    w = csv.writer(out)
    if kind == "members":
        w.writerow(["id", "name", "email", "role", "country", "level", "active", "joined",
                    "program_interest", "next_course_request", "source", "telegram"])
        for u in User.query.order_by(User.id):
            p = u.profile
            w.writerow([u.id, u.full_name, u.email, u.role.name, p.country if p else "", p.english_level if p else "",
                        u.is_active_account, u.created_at.date(),
                        p.program_interest.t("name", get_locale()) if p and p.program_interest else "",
                        p.course_interest_at.date() if p and p.course_interest_at else "",
                        source_name(p.signup_source) if p and p.signup_source else "",
                        p.telegram_username or "" if p else ""])
    elif kind == "attendance":
        w.writerow(["session_id", "session", "batch", "program", "member", "status", "date"])
        for a in Attendance.query.join(Session).order_by(Session.starts_at):
            s = a.session
            w.writerow([s.id, s.title, s.batch.name, s.batch.program.name_en, a.user.full_name, a.status, s.starts_at])
    elif kind == "enrollments":
        w.writerow(["program", "batch", "member", "email", "status", "since"])
        for e in Enrollment.query.join(Batch).order_by(Batch.id):
            w.writerow([e.batch.program.name_en, e.batch.name, e.user.full_name, e.user.email, e.status, e.created_at.date()])
    else:
        abort(404)
    # BOM so Excel opens Arabic names correctly
    return Response("﻿" + out.getvalue(), mimetype="text/csv",
                    headers={"Content-Disposition": f"attachment; filename={kind}.csv"})


# ---------------- placement tests ----------------
@bp.route("/placements")
@role_required(*ALL_STAFF)
def placements():
    import json
    from ..models import PlacementAttempt
    from ..placement.scoring import RUBRIC, level_for, weights_for
    from ..placement.analyse import resume
    status = request.args.get("status", "submitted")
    own = _own_students()       # a trainer: the tests of her own students; the admins: everyone's
    mine = PlacementAttempt.query if own is None else PlacementAttempt.query.filter(PlacementAttempt.user_id.in_(own or [0]))
    q = mine
    if status in ("submitted", "confirmed"):
        q = q.filter_by(status=status)
    rows = q.order_by(PlacementAttempt.created_at.desc()).limit(200).all()
    for r in rows:
        resume(r)               # a hearing that a server restart stopped
    details = {r.id: json.loads(r.details or "{}") for r in rows}
    from ..placement.guest import numbers
    return render_template("admin/placements.html", rows=rows, details=details, guests=numbers(),
                           overrides={r.id: r.confirmed_level for r in rows if r.status == "confirmed"
                                      and (r.final_score is None or r.confirmed_level != level_for(r.final_score))},
                           rubric=RUBRIC, weights={i: weights_for(d) for i, d in details.items()}, status=status,
                           pending=mine.filter_by(status="submitted").count(), confirm=ConfirmForm())


@bp.route("/placements/<int:attempt_id>/confirm", methods=["POST"])
@role_required(*ALL_STAFF)
def confirm_placement(attempt_id):
    """Trainer listens, scores the rubric; the final score combines it with the automatic scores."""
    import json
    from ..models import PlacementAttempt, LEVELS
    from ..models.base import utcnow
    from ..placement.scoring import RUBRIC, trainer_score, final_score, level_for, weights_for
    _confirm()
    a = db.get_or_404(PlacementAttempt, attempt_id)
    if not _can_see_placement(a):
        abort(403)
    f = request.form
    rubric = {}
    for c in RUBRIC:
        v = f.get(c, type=int)
        if v is not None:
            if not 1 <= v <= 5:
                abort(400)
            rubric[c] = v
    if rubric and len(rubric) != len(RUBRIC):
        flash(t("placement.rubric_incomplete"), "error")
        return redirect(url_for("admin.placements") + f"#p{a.id}")
    if rubric:
        a.trainer_rubric = json.dumps(rubric)
        a.trainer_score = trainer_score(rubric)
        a.final_score = final_score(a.quiz_score, a.speaking_score, a.trainer_score,
                                    weights_for(json.loads(a.details or "{}")))
    a.trainer_comment = (f.get("comment") or "").strip()[:2000] or a.trainer_comment
    level = f.get("level")
    if level in ("", "auto", None):
        if a.final_score is None:
            flash(t("placement.rubric_incomplete"), "error")
            return redirect(url_for("admin.placements") + f"#p{a.id}")
        level = level_for(a.final_score)
    if level not in LEVELS:
        abort(400)
    a.status, a.confirmed_level, a.reviewed_by_id, a.reviewed_at = "confirmed", level, current_user.id, utcnow()
    if a.user.profile:
        a.user.profile.english_level = level
    notify(a.user_id, "notif.level_confirmed", url_for("placement.result", attempt_id=a.id), level=level)
    db.session.commit()
    flash(t("flash.saved"), "success")
    return redirect(url_for("admin.placements") + f"#p{a.id}")


# ---------------- course content ----------------
def _can_manage_program(program):
    if current_user.has_role(*STAFF):
        return True
    return any(b.instructor and b.instructor.user_id == current_user.id for b in program.batches)


def _wants_json():
    return request.accept_mimetypes.best == "application/json"


def _lesson_error(msg):
    """A lesson form that can't be saved: JSON for lesson-form.js, else a flash and back to the form."""
    if _wants_json():
        return jsonify({"ok": False, "error": msg}), 400
    flash(msg, "error")
    return redirect(request.url)


@bp.route("/programs/<int:program_id>/content", methods=["GET", "POST"])
@role_required(*ALL_STAFF)
def content(program_id):
    from ..models import CourseModule, Lesson, LESSON_KINDS
    program = db.get_or_404(Program, program_id)
    if not _can_manage_program(program):
        abort(403)
    sched = None
    if request.method == "POST" and request.form.get("action") == "autoschedule":
        _confirm()
        sched = _autoschedule(program, request.form)
        if sched.get("done"):
            flash(t("sched.applied", n=sched["count"]), "success")
            return redirect(url_for("admin.content", program_id=program.id))
    elif request.method == "POST":
        _confirm()
        f = request.form
        action = f.get("action")
        purge = []
        saved_lesson = None
        if action == "module" and f.get("title_en") and f.get("title_ar"):
            db.session.add(CourseModule(program_id=program.id, title_en=f["title_en"][:200], title_ar=f["title_ar"][:200],
                                        position=f.get("position", type=int) or len(program.modules) + 1))
        elif action == "lesson":
            module = db.get_or_404(CourseModule, f.get("module_id", type=int))
            if module.program_id != program.id or not f.get("title_en") or not f.get("title_ar") or f.get("kind") not in LESSON_KINDS:
                return _lesson_error(t("v.required"))
            url = (f.get("video_url") or "").strip()
            if url and not url.startswith("https://"):
                return _lesson_error(t("v.url"))
            lesson = db.session.get(Lesson, f.get("lesson_id", type=int)) if f.get("lesson_id") else None
            if lesson and lesson.module.program_id != program.id:
                abort(403)
            lesson = lesson or Lesson(module_id=module.id)
            lesson.module_id, lesson.kind = module.id, f["kind"]
            lesson.title_en, lesson.title_ar = f["title_en"][:200], f["title_ar"][:200]
            lesson.body_en, lesson.body_ar = f.get("body_en"), f.get("body_ar")
            lesson.video_url = url or None
            from ..courses.tasks import LOCAL_OFFSET, parse_quiz
            quiz_text = (f.get("quiz") or "").strip()[:8000]
            questions, bad = parse_quiz(quiz_text)
            if bad:
                return _lesson_error(t("quiz.bad_lines", lines=", ".join(map(str, bad[:10]))))
            lesson.quiz = quiz_text if questions else None
            pass_pct = f.get("pass_pct", type=int)
            lesson.pass_pct = max(10, min(100, pass_pct)) if pass_pct else None
            # who checks a task: the platform (default) or the trainer (presentations, corrections)
            lesson.review_mode = "teacher" if (f.get("review_mode") == "teacher" and lesson.kind == "task") else None
            lesson.position = f.get("position", type=int) or len(module.lessons) + 1
            from datetime import datetime as _dt
            was_open, opened = lesson.id is not None and lesson.is_released(), lesson.publish_at
            try:   # typed on the platform's clock (Riyadh), kept in UTC
                lesson.publish_at = (_dt.strptime(f.get("publish_at"), "%Y-%m-%dT%H:%M") - LOCAL_OFFSET
                                     if f.get("publish_at") else None)
            except ValueError:
                lesson.publish_at = None
            if lesson.publish_at is None and was_open:
                lesson.publish_at = opened          # already open: emptying the date does not open it again
            elif lesson.publish_at is None:
                # open now: keep the moment it opened, so it shows in "today's tasks" and the bot announces it
                # (telegram/task_nudges.py goes by the opening time)
                lesson.publish_at = utcnow()
            # announced right away if open now; a future date is announced when it opens
            lesson.release_notified = lesson.is_released()
            db.session.add(lesson)
            saved_lesson = lesson
            if not f.get("lesson_id") and lesson.is_released():
                for b in program.batches:
                    notify_batch(b, "notif.new_lesson", url_for("courses.course", slug=program.slug),
                                 title=lesson.title_en, title_ar=lesson.title_ar)
        elif action == "delete_lesson":
            lesson = db.get_or_404(Lesson, f.get("lesson_id", type=int))
            if lesson.module.program_id != program.id:
                abort(403)
            purge = collect_keys(lesson.files)
            db.session.delete(lesson)
        elif action == "challenge":
            from datetime import date as _date
            from ..models import DailyChallenge
            try:
                day = _date.fromisoformat(f.get("day", ""))
            except ValueError:
                day = None
            if not day or not f.get("prompt_en") or not f.get("prompt_ar"):
                flash(t("v.required"), "error")
                return redirect(request.url)
            ch = DailyChallenge.query.filter_by(day=day, program_id=program.id).first() or DailyChallenge(day=day, program_id=program.id)
            ch.prompt_en, ch.prompt_ar = f["prompt_en"][:300], f["prompt_ar"][:300]
            ch.questions = (f.get("questions") or "")[:2000]
            db.session.add(ch)
        elif action == "delete_challenge":
            from ..models import DailyChallenge
            ch = db.get_or_404(DailyChallenge, f.get("challenge_id", type=int))
            if ch.program_id != program.id:
                abort(403)
            db.session.delete(ch)
        elif action == "delete_module":
            module = db.get_or_404(CourseModule, f.get("module_id", type=int))
            if module.program_id != program.id:
                abort(403)
            purge = collect_keys([lf for ls in module.lessons for lf in ls.files])
            db.session.delete(module)
        db.session.commit()
        delete_keys(purge)   # stored videos/PDFs go only after the rows are gone
        if saved_lesson is not None and _wants_json():   # lesson-form.js saves first, then adds pictures/files
            return jsonify({"ok": True, "id": saved_lesson.id})
        flash(t("flash.saved"), "success")
        return redirect(url_for("admin.content", program_id=program.id))
    edit = db.session.get(Lesson, request.args.get("edit", type=int)) if request.args.get("edit") else None
    if edit and edit.module.program_id != program.id:
        edit = None
    from datetime import date as _date
    from ..models import DailyChallenge
    challenges = (DailyChallenge.query.filter(DailyChallenge.program_id == program.id, DailyChallenge.day >= _date.today())
                  .order_by(DailyChallenge.day).all())
    from ..courses.schedule import DAY_CODES
    from ..storage import r2_configured
    from ..models import TelegramImport
    imports = (TelegramImport.query.filter_by(program_id=program.id).order_by(TelegramImport.created_at.desc()).limit(5).all())
    return render_template("admin/content.html", program=program, kinds=LESSON_KINDS, edit=edit, confirm=ConfirmForm(),
                           challenges=challenges, sched=sched, day_codes=DAY_CODES, imports=imports,
                           storage_name="Cloudflare R2" if r2_configured() else None,
                           max_mb=current_app.config["MEDIA_MAX_MB"])


def _autoschedule(program, f):
    """Preview or apply the automatic release plan (optionally adding many lessons pasted at once)."""
    from datetime import date as _date, time as _time
    from ..models import CourseModule, Lesson, LESSON_KINDS
    from ..models.base import utcnow
    from ..courses.schedule import plan_release, ordered_lessons, parse_bulk, DAY_CODES
    from ..courses.tasks import LOCAL_OFFSET
    form = {k: f.get(k, "") for k in ("start", "at", "scope", "bulk", "module_id")}
    form["days"] = [d for d in f.getlist("days") if d in DAY_CODES]
    form["per"] = {k: f.get(f"per_{k}", type=int) or 1 for k in LESSON_KINDS}
    res = {"form": form, "rows": [], "errors": []}
    try:
        start = _date.fromisoformat(form["start"])
        at = _time.fromisoformat(form["at"] or "08:00")
    except ValueError:
        res["errors"].append(t("sched.bad_date"))
        return res
    new_rows, bad = parse_bulk(form["bulk"]) if form["bulk"].strip() else ([], [])
    if bad:
        res["errors"].append(t("sched.bad_lines", lines=", ".join(map(str, bad[:10]))))
    module = None
    if new_rows:
        module = db.session.get(CourseModule, f.get("module_id", type=int))
        if not module or module.program_id != program.id:
            res["errors"].append(t("sched.pick_module"))
            return res
    now = utcnow()
    existing = [ls for ls in ordered_lessons(program) if not ls.week_no]   # weekly-plan lessons follow their batch
    if form["scope"] != "all":
        existing = [ls for ls in existing if ls.publish_at and ls.publish_at > now]
    pending = []
    if new_rows:
        pos = max([ls.position for ls in module.lessons] or [0])
        for i, r in enumerate(new_rows, start=1):
            pending.append(Lesson(module_id=module.id, position=pos + i, **r))
    # new lessons go after the module's existing ones, so keep course order: rebuild the list in order
    lessons = existing + pending
    order = {id(ls): (ls.module.position if ls.module else module.position, ls.position) for ls in existing}
    for ls in pending:
        order[id(ls)] = (module.position, ls.position)
    lessons.sort(key=lambda ls: order[id(ls)])
    days = {DAY_CODES.index(d) for d in form["days"]}
    plan = plan_release(lessons, start, at, days, form["per"], now)
    res["rows"] = [{"title": (ls.title_ar, ls.title_en), "kind": ls.kind, "when": when, "new": ls in pending} for ls, when in plan]
    if f.get("step") == "apply" and not res["errors"] and plan:
        for ls, when in plan:
            when -= LOCAL_OFFSET          # chosen on the platform's clock (Riyadh), kept in UTC
            ls.publish_at = when
            ls.release_notified = when <= now
            db.session.add(ls)
        db.session.commit()
        res.update(done=True, count=len(plan))
    return res


@bp.route("/programs/<int:program_id>/course-progress")
@role_required(*ALL_STAFF)
def course_report(program_id):
    from ..models import LessonProgress
    program = db.get_or_404(Program, program_id)
    if not _can_manage_program(program):
        abort(403)
    lessons = [ls for m in program.modules for ls in m.lessons]
    learners = {}
    for b in _own_batches(program):
        for e in b.enrollments:
            if e.status in SEAT_STATUSES:
                learners[e.user_id] = e.user
    rows = LessonProgress.query.filter(LessonProgress.lesson_id.in_([ls.id for ls in lessons] or [0])).all()
    grid = {(r.user_id, r.lesson_id): r for r in rows}
    return render_template("admin/course_report.html", program=program, lessons=lessons, learners=list(learners.values()), grid=grid)



# ---------------- trainer workspace ----------------
@bp.route("/teach")
@role_required(*ALL_STAFF)
def teach():
    """One screen for trainers: their programs, scheduled lessons, daily challenges and upcoming sessions."""
    from datetime import date as _date
    from ..models import Lesson, CourseModule, DailyChallenge
    from ..models.base import utcnow
    programs = [p for p in Program.query.order_by(Program.sort_order) if _can_manage_program(p)]
    pids = [p.id for p in programs] or [0]
    scheduled = (Lesson.query.join(CourseModule).filter(CourseModule.program_id.in_(pids), Lesson.publish_at > utcnow())
                 .order_by(Lesson.publish_at).all())
    challenges = (DailyChallenge.query.filter(DailyChallenge.day >= _date.today(),
                                              (DailyChallenge.program_id.in_(pids)) | (DailyChallenge.program_id.is_(None)))
                  .order_by(DailyChallenge.day).limit(14).all())
    batch_ids = [b.id for b in _visible_batches()] or [0]
    sessions = (Session.query.filter(Session.batch_id.in_(batch_ids), Session.starts_at > utcnow())
                .order_by(Session.starts_at).limit(10).all())
    return render_template("admin/teach.html", programs=programs, scheduled=scheduled, challenges=challenges,
                           sessions=sessions, batches=_visible_batches())


# ---------------- membership ----------------
@bp.route("/members/<int:user_id>/membership", methods=["POST"])
@role_required(*STAFF)
def set_membership(user_id):
    from datetime import timedelta
    from ..models.base import utcnow
    _confirm()
    user = db.get_or_404(User, user_id)
    action = request.form.get("action")
    if action == "activate":
        months = min(max(request.form.get("months", type=int) or 1, 1), 12)
        plan = request.form.get("plan") if request.form.get("plan") in ("free", "basic", "plus", "premium") else "basic"
        start = user.membership_until if (user.membership_status == "active" and user.membership_until and user.membership_until > utcnow()) else utcnow()
        user.membership_status, user.membership_plan = "active", plan
        user.membership_until = start + timedelta(days=30 * months)
        notify(user.id, "notif.membership_active", url_for("member.dashboard"), date=user.membership_until.strftime("%Y-%m-%d"))
    elif action == "trial":
        user.membership_status, user.trial_ends_at = "trial", utcnow() + timedelta(days=7)
    elif action == "expire":
        user.membership_status = "expired"
    elif action == "founding":
        from ..founding import grant
        if user.is_staff or user.has_role("trainer"):
            abort(400)
        grant(user, by_admin=True)
    elif action == "unfounding":
        from ..founding import revoke
        revoke(user)
    else:
        abort(400)
    db.session.commit()
    flash(t("flash.saved"), "success")
    return redirect(request.referrer or url_for("admin.members"))


# ---------------- stories library: now the Book Club (admin/book_routes.py) ----------------
@bp.route("/stories")
@role_required(*ALL_STAFF)
def stories():
    return redirect(url_for("admin.books"), code=301)


# ---------------- home-page topic slides (trainers + admins) ----------------
@bp.route("/featured", methods=["GET", "POST"])
@role_required(*ALL_STAFF)
def featured():
    from datetime import date
    from ..models import FeaturedTopic, FEATURE_ART
    if request.method == "POST":
        _confirm()
        f = request.form
        if f.get("action") == "delete":
            db.session.delete(db.get_or_404(FeaturedTopic, f.get("item_id", type=int)))
        else:
            item = db.session.get(FeaturedTopic, f.get("item_id", type=int)) if f.get("item_id") else FeaturedTopic(created_by_id=current_user.id)
            if not (f.get("title_en") or "").strip() or not (f.get("title_ar") or "").strip():
                flash(t("v.required"), "error")
                return redirect(request.url)
            link = (f.get("link") or "").strip()[:300]
            if link and not (link.startswith("/") and not link.startswith("//")) and not link.startswith("https://"):
                flash(t("featured.bad_link"), "error")
                return redirect(request.url)
            for k, n in (("eyebrow", 120), ("title", 160), ("text", 400), ("button", 60)):
                for lg in ("en", "ar"):
                    setattr(item, f"{k}_{lg}", (f.get(f"{k}_{lg}") or "").strip()[:n] or None)
            item.link = link or None
            item.art = f.get("art") if f.get("art") in FEATURE_ART else "books"
            parse = lambda v: date.fromisoformat(v) if v else None  # noqa: E731
            try:
                item.starts_on, item.ends_on = parse(f.get("starts_on")), parse(f.get("ends_on"))
            except ValueError:
                abort(400)
            item.position = f.get("position", type=int) or 1
            item.is_active = bool(f.get("is_active"))
            db.session.add(item)
        db.session.commit()
        flash(t("flash.saved"), "success")
        return redirect(url_for("admin.featured"))
    edit = db.session.get(FeaturedTopic, request.args.get("edit", type=int)) if request.args.get("edit") else None
    return render_template("admin/featured.html", items=FeaturedTopic.query.order_by(FeaturedTopic.position, FeaturedTopic.id).all(),
                           arts=FEATURE_ART, edit=edit, today=date.today(), confirm=ConfirmForm())



# ---------------- certificates (trainers + admins) ----------------
def _can_certify(program, user_id):
    """Admins: any certificate. A trainer: only a student with a confirmed seat in her own batch of that course."""
    if current_user.has_role(*STAFF):
        return True
    if not program or not _can_manage_program(program):
        return False
    from ..models import PAID_ENROLLMENT
    own = _own_students(program, PAID_ENROLLMENT)
    return own is None or user_id in own


@bp.route("/certificates", methods=["GET", "POST"])
@role_required(*ALL_STAFF)
def certificates():
    from ..services import issue_course_certificate
    if request.method == "POST":
        _confirm()
        f = request.form
        if f.get("action") in ("revoke", "restore"):
            c = db.get_or_404(Certificate, f.get("cert_id", type=int))
            if not _can_certify(c.the_program, c.user_id):
                abort(403)
            c.revoked = f.get("action") == "revoke"
        elif f.get("action") == "issue":
            user = User.query.filter_by(email=(f.get("email") or "").strip().lower()).first()
            program = db.session.get(Program, f.get("program_id", type=int))
            if not user or not program:
                flash(t("cert.issue_missing"), "error")
                return redirect(url_for("admin.certificates"))
            if not _can_certify(program, user.id):
                flash(t("cert.not_yours"), "error")
                return redirect(url_for("admin.certificates"))
            issue_course_certificate(user, program, name=f.get("name") or None, issued_by=current_user)
        else:
            abort(400)
        db.session.commit()
        flash(t("flash.saved"), "success")
        return redirect(url_for("admin.certificates"))
    q = Certificate.query.order_by(Certificate.created_at.desc())
    own = _own_students()
    if own is not None:
        q = q.filter(Certificate.user_id.in_(own or [0]))
    rows = [c for c in q.limit(300) if own is None or _can_certify(c.the_program, c.user_id)]
    programs = [p for p in Program.query.order_by(Program.sort_order) if _can_manage_program(p)]
    from ..courses.completion import issued_early
    return render_template("admin/certificates.html", rows=rows, early={c.id for c in rows if issued_early(c)}, programs=programs,
                           confirm=ConfirmForm())


# ---------------- members' ratings of the platform ----------------
@bp.route("/reviews", methods=["GET", "POST"])
@role_required(*STAFF)
def reviews():
    from ..models import PlatformReview, REVIEW_ASPECTS, REVIEW_STATUSES
    if request.method == "POST":
        _confirm()
        r = db.get_or_404(PlatformReview, request.form.get("review_id", type=int))
        status = request.form.get("status")
        if status not in REVIEW_STATUSES:
            abort(400)
        r.status = status
        db.session.commit()
        flash(t("flash.saved"), "success")
        return redirect(url_for("admin.reviews", status=request.args.get("status")) + f"#r{r.id}")
    status = request.args.get("status") if request.args.get("status") in REVIEW_STATUSES else None
    allr = PlatformReview.query.all()
    n = len(allr)

    def avg(field):
        vals = [getattr(x, field) for x in allr if getattr(x, field)]
        return round(sum(vals) / len(vals), 1) if vals else None
    rec = [x.recommend for x in allr if x.recommend is not None]
    summary = {"n": n, "overall": avg("rating"), "aspects": {a: avg(a) for a in REVIEW_ASPECTS},
               "recommend": round(100 * sum(rec) / len(rec)) if rec else None,
               "dist": {s: sum(1 for x in allr if x.rating == s) for s in range(5, 0, -1)},
               "pending": sum(1 for x in allr if x.status == "pending")}
    q = PlatformReview.query
    if status:
        q = q.filter_by(status=status)
    return render_template("admin/reviews.html", items=q.order_by(PlatformReview.updated_at.desc()).all(),
                           summary=summary, status=status, aspects=REVIEW_ASPECTS)


from . import media_routes  # noqa: E402,F401  (registers upload, Telegram import and signature routes)
from . import book_routes  # noqa: E402,F401  (registers the Book Club admin pages)
from . import contest_routes  # noqa: E402,F401  (the weekly contest and its 20% discounts)
from . import support_routes  # noqa: E402,F401  (questions Dalila passed on to the team)
from . import suggestion_routes  # noqa: E402,F401  (members' improvement suggestions -> GitHub issues)


# ---------------- team Telegram group ----------------
@bp.route("/team-group", methods=["GET", "POST"])
@role_required(*STAFF)
def team_group():
    """Staff connect the team's Telegram group: pick the group the bot has seen, create the topics with their
    pinned messages in one press, and switch the automatic alerts on or off."""
    from ..models import TeamGroup, TeamTopic
    from ..telegram import bot, team
    from ..telegram.team_topics import TOPICS
    if request.method == "POST":
        _confirm()
        action = request.form.get("action")
        g = team.selected_group()
        if action == "select":
            g = team.select_group(request.form.get("group_id", type=int))
            flash(t("team.selected", name=g.title) if g else t("team.no_group"), "success" if g else "error")
        elif action == "create" and g and bot.enabled():
            created, skipped, error = team.create_topics(g)
            if error:
                flash(t("team.create_error", n=created, error=error), "error")
            else:
                flash(t("team.created", n=created, skipped=skipped), "success")
        elif action == "notify" and g:
            g.notify = not g.notify
            db.session.commit()
            flash(t("flash.saved"), "success")
        elif action == "test" and g:
            ok = team.alert("welcome", "✅ تجربة: التنبيهات التلقائية من المنصة تعمل.")
            flash(t("team.test_sent") if ok else t("team.test_failed"), "success" if ok else "error")
        else:
            abort(400)
        return redirect(url_for("admin.team_group"))
    g = team.selected_group()
    made = {tp.key: tp for tp in TeamTopic.query.filter_by(chat_id=g.chat_id)} if g else {}
    return render_template("admin/team_group.html", bot_on=bot.enabled(),
                           bot_username=current_app.config.get("TELEGRAM_BOT_USERNAME"),
                           groups=TeamGroup.query.order_by(TeamGroup.last_seen.desc()).all(), group=g,
                           topics=TOPICS, made=made)
from . import challenge_routes  # noqa: E402,F401  (registers the learning-center challenge pages)
from . import clinic_routes  # noqa: E402,F401  (Tower 1 grammar / pronunciation clinic)
from . import points_routes  # noqa: E402,F401  (castle points settings)
from . import free_month_routes  # noqa: E402,F401  (the free month and its renewal)
from . import contact_routes  # noqa: E402,F401  (subscription contact link)
from . import tower_open_routes  # noqa: E402,F401  (which towers are open)
from . import summary_routes  # noqa: E402,F401  (the first mark for weekly summaries)
from . import coach_voice_routes  # noqa: E402,F401  (the speaking coach's voice)
from . import challenge_week  # noqa: E402,F401  (weekly challenge plan + announcement)
from . import tower2_routes  # noqa: E402,F401  (Tower 2 free courses, their sessions and distinguished members)
from . import add_students  # noqa: E402,F401  (admins / the batch trainer add members to a batch)
