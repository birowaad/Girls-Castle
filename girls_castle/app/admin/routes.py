import csv
import io

from flask import Blueprint, render_template, request, redirect, url_for, flash, abort, Response
from flask_login import current_user

from ..decorators import role_required
from ..extensions import db
from ..forms import (ProgramForm, BatchForm, SessionForm, ResourceForm, TopicForm, FeedbackForm,
                     RoleForm, InstructorForm, ConfirmForm)
from ..i18n import translate as t, get_locale
from ..models import (User, Role, Program, Batch, Enrollment, Instructor, Session, Attendance, LearningResource,
                      DiscussionTopic, Post, Comment, Report, Feedback, Certificate,
                      ATTENDANCE_STATUSES, SUPER_ADMIN, ADMIN, TRAINER)
from ..services import platform_stats, notify, notify_batch, award, new_certificate_code, check_achievements
from ..uploads import save_upload

bp = Blueprint("admin", __name__)
STAFF = (SUPER_ADMIN, ADMIN)
ALL_STAFF = (SUPER_ADMIN, ADMIN, TRAINER)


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


def _confirm():
    if not ConfirmForm().validate_on_submit():
        abort(400)


# ---------------- dashboard ----------------
@bp.route("/")
@role_required(*ALL_STAFF)
def dashboard():
    return render_template("admin/dashboard.html", stats=platform_stats(), batches=_visible_batches()[:8],
                           reports=Report.query.filter_by(resolved=False).count())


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
    feedback = Feedback.query.filter_by(user_id=user.id).order_by(Feedback.created_at.desc()).all()
    return render_template("admin/member_detail.html", user=user, form=form, feedback=feedback, confirm=ConfirmForm())


# ---------------- programs ----------------
@bp.route("/programs")
@role_required(*STAFF)
def programs():
    return render_template("admin/programs.html", programs=Program.query.order_by(Program.sort_order).all())


@bp.route("/programs/new", methods=["GET", "POST"])
@bp.route("/programs/<int:program_id>/edit", methods=["GET", "POST"])
@role_required(*STAFF)
def program_form(program_id=None):
    program = db.get_or_404(Program, program_id) if program_id else Program()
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


@bp.route("/batches/new", methods=["GET", "POST"])
@bp.route("/batches/<int:batch_id>/edit", methods=["GET", "POST"])
@role_required(*STAFF)
def batch_form(batch_id=None):
    batch = db.get_or_404(Batch, batch_id) if batch_id else Batch()
    form = BatchForm(obj=batch)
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
        cert = Certificate(user_id=user_id, batch_id=batch.id, code=new_certificate_code(), issued_by_id=current_user.id)
        db.session.add(cert)
        notify(user_id, "notif.certificate", url_for("member.certificate", code=cert.code),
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
        if topic.kind == "announcement":
            for u in User.query.filter_by(is_active_account=True):
                notify(u.id, "notif.announcement", url_for("community.index"), title=topic.title_en, title_ar=topic.title_ar)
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
        if rep.comment:
            rep.comment.is_hidden = True
        elif rep.post:
            rep.post.is_hidden = True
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


# ---------------- reports (CSV) ----------------
@bp.route("/reports/<kind>.csv")
@role_required(*STAFF)
def export(kind):
    out = io.StringIO()
    w = csv.writer(out)
    if kind == "members":
        w.writerow(["id", "name", "email", "role", "country", "level", "active", "joined"])
        for u in User.query.order_by(User.id):
            p = u.profile
            w.writerow([u.id, u.full_name, u.email, u.role.name, p.country if p else "", p.english_level if p else "",
                        u.is_active_account, u.created_at.date()])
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
    rows = PlacementAttempt.query.order_by(PlacementAttempt.created_at.desc()).limit(200).all()
    return render_template("admin/placements.html", rows=rows, details={r.id: json.loads(r.details or "{}") for r in rows},
                           confirm=ConfirmForm())


@bp.route("/placements/<int:attempt_id>/confirm", methods=["POST"])
@role_required(*ALL_STAFF)
def confirm_placement(attempt_id):
    from ..models import PlacementAttempt, LEVELS
    _confirm()
    a = db.get_or_404(PlacementAttempt, attempt_id)
    level = request.form.get("level")
    if level not in LEVELS:
        abort(400)
    a.status, a.confirmed_level, a.reviewed_by_id = "confirmed", level, current_user.id
    if a.user.profile:
        a.user.profile.english_level = level
    notify(a.user_id, "notif.level_confirmed", url_for("member.dashboard"), level=level)
    db.session.commit()
    flash(t("flash.saved"), "success")
    return redirect(url_for("admin.placements"))


# ---------------- course content ----------------
def _can_manage_program(program):
    if current_user.has_role(*STAFF):
        return True
    return any(b.instructor and b.instructor.user_id == current_user.id for b in program.batches)


@bp.route("/programs/<int:program_id>/content", methods=["GET", "POST"])
@role_required(*ALL_STAFF)
def content(program_id):
    from ..models import CourseModule, Lesson, LESSON_KINDS
    program = db.get_or_404(Program, program_id)
    if not _can_manage_program(program):
        abort(403)
    if request.method == "POST":
        _confirm()
        f = request.form
        action = f.get("action")
        if action == "module" and f.get("title_en") and f.get("title_ar"):
            db.session.add(CourseModule(program_id=program.id, title_en=f["title_en"][:200], title_ar=f["title_ar"][:200],
                                        position=f.get("position", type=int) or len(program.modules) + 1))
        elif action == "lesson":
            module = db.get_or_404(CourseModule, f.get("module_id", type=int))
            if module.program_id != program.id or not f.get("title_en") or not f.get("title_ar") or f.get("kind") not in LESSON_KINDS:
                flash(t("v.required"), "error")
                return redirect(request.url)
            url = (f.get("video_url") or "").strip()
            if url and not url.startswith("https://"):
                flash(t("v.url"), "error")
                return redirect(request.url)
            lesson = db.session.get(Lesson, f.get("lesson_id", type=int)) if f.get("lesson_id") else None
            if lesson and lesson.module.program_id != program.id:
                abort(403)
            lesson = lesson or Lesson(module_id=module.id)
            lesson.module_id, lesson.kind = module.id, f["kind"]
            lesson.title_en, lesson.title_ar = f["title_en"][:200], f["title_ar"][:200]
            lesson.body_en, lesson.body_ar = f.get("body_en"), f.get("body_ar")
            lesson.video_url = url or None
            lesson.position = f.get("position", type=int) or len(module.lessons) + 1
            db.session.add(lesson)
            if not f.get("lesson_id"):
                for b in program.batches:
                    notify_batch(b, "notif.new_lesson", url_for("courses.course", slug=program.slug),
                                 title=lesson.title_en, title_ar=lesson.title_ar)
        elif action == "delete_lesson":
            lesson = db.get_or_404(Lesson, f.get("lesson_id", type=int))
            if lesson.module.program_id != program.id:
                abort(403)
            db.session.delete(lesson)
        elif action == "delete_module":
            module = db.get_or_404(CourseModule, f.get("module_id", type=int))
            if module.program_id != program.id:
                abort(403)
            db.session.delete(module)
        db.session.commit()
        flash(t("flash.saved"), "success")
        return redirect(url_for("admin.content", program_id=program.id))
    edit = db.session.get(Lesson, request.args.get("edit", type=int)) if request.args.get("edit") else None
    return render_template("admin/content.html", program=program, kinds=LESSON_KINDS, edit=edit, confirm=ConfirmForm())


@bp.route("/programs/<int:program_id>/course-progress")
@role_required(*ALL_STAFF)
def course_report(program_id):
    from ..models import LessonProgress
    program = db.get_or_404(Program, program_id)
    if not _can_manage_program(program):
        abort(403)
    lessons = [ls for m in program.modules for ls in m.lessons]
    learners = {}
    for b in program.batches:
        for e in b.enrollments:
            if e.status in ("pending", "active", "completed"):
                learners[e.user_id] = e.user
    rows = LessonProgress.query.filter(LessonProgress.lesson_id.in_([ls.id for ls in lessons] or [0])).all()
    grid = {(r.user_id, r.lesson_id): r for r in rows}
    return render_template("admin/course_report.html", program=program, lessons=lessons, learners=list(learners.values()), grid=grid)
