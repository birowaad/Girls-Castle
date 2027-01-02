"""Admin side of the learning-center challenges: add / edit / publish challenges, their YouTube lesson links,
the trainer who leads each one, and review what members sent in. Admins and trainers can manage challenges."""
from datetime import date, timedelta

from flask import render_template, request, redirect, url_for, flash, abort
from flask_login import current_user

from ..decorators import role_required
from ..extensions import db
from ..i18n import translate as t
from ..models import (Challenge, ChallengeEntry, CHALLENGE_SKILLS, CHALLENGE_PERIODS, DEFAULT_MINUTES, LEVELS, User, Role,
                      youtube_id, SUPER_ADMIN, ADMIN, TRAINER)
from ..models.base import utcnow
from ..services import notify
from .routes import bp, _can_see_work, _confirm

from ..coach.challenge import COACH_CHOICES

ALL_STAFF = (SUPER_ADMIN, ADMIN, TRAINER)
IMAGE_MAX_SIDE = 1280      # a task picture is made this small (JPEG ~80-150 KB) so it opens on slow networks
IMAGE_MAX_BYTES = 8 * 1024 * 1024


def save_task_image(file_storage):
    """Resize a task picture, drop its metadata, store it with save_upload. Returns the stored name or None."""
    import io
    from PIL import Image, ImageOps, UnidentifiedImageError
    from werkzeug.datastructures import FileStorage
    from ..uploads import save_upload
    raw = file_storage.read(IMAGE_MAX_BYTES + 1)
    if not raw or len(raw) > IMAGE_MAX_BYTES:
        return None
    try:
        img = Image.open(io.BytesIO(raw))
        img = ImageOps.exif_transpose(img).convert("RGB")
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError):
        return None
    img.thumbnail((IMAGE_MAX_SIDE, IMAGE_MAX_SIDE), Image.LANCZOS)
    out = io.BytesIO()
    img.save(out, "JPEG", quality=72, optimize=True, progressive=True)
    out.seek(0)
    return save_upload(FileStorage(stream=out, filename="task.jpg", content_type="image/jpeg"))
PERIOD_DAYS = {"weekly": 7, "monthly": 30}

# The first three challenges (pronunciation, shadowing, grammar), added as drafts: the trainer adds the
# YouTube link from the platform's channel, checks the dates, then publishes.
STARTERS = [
    dict(skill="pronunciation", period="weekly", level="A1-A2",
         title_en="TH week: think, three, this, that", title_ar="أسبوع صوت TH: think, three, this, that",
         description_en="Watch the lesson, then practise the two TH sounds every day: the soft /θ/ (think, three) "
                        "and the voiced /ð/ (this, mother). Put your tongue lightly between your teeth.",
         description_ar="شاهدي الدرس، ثم تدرّبي كل يوم على صوتَي TH: الصوت الهامس /θ/ (think, three) والصوت المجهور /ð/ "
                        "(this, mother). ضعي طرف لسانكِ بخفة بين أسنانكِ.",
         task_en="Record yourself saying: \"I think these three things are better than those.\" "
                 "Paste the link to your voice note, or write how it went.",
         task_ar="سجّلي صوتكِ وأنتِ تقولين: \"I think these three things are better than those.\" "
                 "ضعي رابط التسجيل الصوتي، أو اكتبي كيف كانت التجربة."),
    dict(skill="shadowing", period="weekly", level="B1-B2",
         title_en="Shadow one minute a day", title_ar="شادوينق: دقيقة واحدة كل يوم",
         description_en="Play the same one-minute clip every day. Day 1-2: listen with the transcript. "
                        "Day 3-5: speak along with the speaker. Day 6-7: record yourself and compare.",
         description_ar="شغّلي المقطع نفسه (دقيقة واحدة) كل يوم. اليوم 1-2: استمعي مع النص. "
                        "اليوم 3-5: تكلّمي مع المتحدثة في الوقت نفسه. اليوم 6-7: سجّلي صوتكِ وقارني.",
         task_en="On your last day, send a recording of you shadowing the clip, and one sentence you found hard.",
         task_ar="في آخر يوم، أرسلي تسجيلًا لكِ وأنتِ تقلّدين المقطع، وجملة واحدة وجدتِها صعبة."),
    dict(skill="grammar", period="weekly", level=None,
         title_en="Present perfect week: have you ever...?", title_ar="أسبوع المضارع التام: ?...Have you ever",
         description_en="A short lesson from the grammar trainer on the present perfect (experiences, \"just / already / yet\", "
                        "\"for / since\"), then a live practice room with the trainer where you split into small groups.",
         description_ar="درس قصير من مدرّبة القواعد عن المضارع التام (التجارب، just / already / yet، for / since)، "
                        "ثم غرفة تدريب مباشرة مع المدرّبة تنقسمن فيها إلى مجموعات صغيرة.",
         task_en="Write 5 true sentences about your life with the present perfect (e.g. \"I have never been to Japan.\").",
         task_ar="اكتبي 5 جمل صحيحة عن حياتكِ بالمضارع التام (مثل: \"I have never been to Japan.\")."),
]


def _trainers():
    return (User.query.join(Role).filter(Role.name.in_(ALL_STAFF), User.is_active_account.is_(True))
            .order_by(User.full_name).all())


def _date(value):
    try:
        return date.fromisoformat(value) if value else None
    except ValueError:
        return None


def _text(name, n=4000):
    return (request.form.get(name) or "").strip()[:n] or None


def _save(c):
    """Fill a challenge from the form. Returns False (with a flash) if something is missing or wrong."""
    f = request.form
    title_ar, title_en = _text("title_ar", 200), _text("title_en", 200)
    if not (title_ar or title_en):
        flash(t("ch.admin_need_title"), "error")
        return False
    video = _text("video_url", 500)
    if video and not youtube_id(video):
        flash(t("ch.admin_youtube_only"), "error")
        return False
    c.skill = f.get("skill") if f.get("skill") in CHALLENGE_SKILLS else CHALLENGE_SKILLS[0]
    c.period = f.get("period") if f.get("period") in CHALLENGE_PERIODS else "weekly"
    c.level = f.get("level") if f.get("level") in LEVELS else None
    c.title_ar, c.title_en = title_ar or title_en, title_en or title_ar
    c.description_ar, c.description_en = _text("description_ar"), _text("description_en")
    c.task_ar, c.task_en = _text("task_ar"), _text("task_en")
    c.video_url = video
    start = _date(f.get("starts_on")) or c.starts_on or date.today()
    end = _date(f.get("ends_on"))
    if not end or end < start:
        end = start + timedelta(days=PERIOD_DAYS[c.period] - 1)
    c.starts_on, c.ends_on = start, end
    program_id = f.get("program_id", type=int)   # empty = free (Tower 2); a programme = Tower 1, confirmed seats only
    c.program_id = program_id if program_id in {p.id for p in _programs()} else None
    minutes = f.get("minutes", type=int)   # practice time a finished challenge adds to her hours; empty = default
    c.minutes = min(max(minutes, 5), 600) if minutes else None
    coach = f.get("coach_minutes", type=int)   # coach goal (minutes) for the achievement; empty = no coach practice
    c.coach_minutes = min(max(coach, 1), 60) if coach else None
    if f.get("remove_image"):
        c.image_key = None
    pic = request.files.get("image")
    if pic and pic.filename:
        key = save_task_image(pic)
        if not key:
            flash(t("ch.admin_image_bad"), "error")
            return False
        c.image_key = key
    trainer_id = f.get("trainer_id", type=int)
    c.trainer_id = trainer_id if trainer_id in {u.id for u in _trainers()} else None
    c.is_published = bool(f.get("is_published"))
    return True


def _programs():
    from ..models import Program
    return Program.query.order_by(Program.sort_order, Program.id).all()


def _page(edit=None):
    rows = Challenge.query.order_by(Challenge.ends_on.desc(), Challenge.id.desc()).all()
    today = date.today()
    from .challenge_week import week_plan, schedule_context
    return render_template("admin/challenges.html", edit=edit, today=today, trainers=_trainers(),
                           weeks=[] if edit else week_plan(today), **schedule_context(),
                           running=[c for c in rows if c.state(today) != "ended"],
                           ended=[c for c in rows if c.state(today) == "ended"][:30],
                           skills=CHALLENGE_SKILLS, periods=CHALLENGE_PERIODS, levels=LEVELS,
                           default_minutes=DEFAULT_MINUTES, programs=_programs(), coach_choices=COACH_CHOICES)


@bp.route("/challenges", methods=["GET", "POST"])
@role_required(*ALL_STAFF)
def challenges():
    if request.method == "GET":
        from ..challenge_schedule import ensure_upcoming
        ensure_upcoming()       # the schedule's drafts are ready even if the background loop is not running
    if request.method == "POST":
        _confirm()
        c = Challenge(created_by_id=current_user.id)
        if not _save(c):
            return _page()
        db.session.add(c)
        db.session.commit()
        flash(t("flash.saved"), "success")
        return redirect(url_for("admin.challenges"))
    return _page()


@bp.route("/challenges/<int:challenge_id>", methods=["GET", "POST"])
@role_required(*ALL_STAFF)
def challenge_edit(challenge_id):
    c = db.get_or_404(Challenge, challenge_id)
    if request.method == "POST":
        _confirm()
        if _save(c):
            db.session.commit()
            flash(t("flash.saved"), "success")
            return redirect(url_for("admin.challenge_edit", challenge_id=c.id))
        db.session.rollback()
    return _page(edit=c)


@bp.route("/challenges/<int:challenge_id>/delete", methods=["POST"])
@role_required(SUPER_ADMIN, ADMIN)
def challenge_delete(challenge_id):
    _confirm()
    c = db.get_or_404(Challenge, challenge_id)
    db.session.delete(c)
    db.session.commit()
    flash(t("flash.deleted"), "info")
    return redirect(url_for("admin.challenges"))


@bp.route("/challenges/starters", methods=["POST"])
@role_required(*ALL_STAFF)
def challenge_starters():
    """Add the three starter challenges as drafts (skipped if a challenge with the same title exists)."""
    _confirm()
    today = date.today()
    n = 0
    for s in STARTERS:
        if Challenge.query.filter_by(title_en=s["title_en"]).first():
            continue
        days = PERIOD_DAYS[s["period"]]
        db.session.add(Challenge(created_by_id=current_user.id, starts_on=today, ends_on=today + timedelta(days=days - 1),
                                 is_published=False, **s))
        n += 1
    db.session.commit()
    flash(t("ch.admin_starters_added", n=n), "success")
    return redirect(url_for("admin.challenges"))


@bp.route("/challenges/entry/<int:entry_id>/review", methods=["POST"])
@role_required(*ALL_STAFF)
def challenge_review(entry_id):
    _confirm()
    e = db.get_or_404(ChallengeEntry, entry_id)
    if e.challenge.program and not _can_see_work(e.challenge.program, e.user_id):
        abort(403)
    e.feedback = _text("feedback", 2000)
    e.status = "reviewed"
    e.reviewed_at, e.reviewed_by_id = utcnow(), current_user.id
    e.done_at = e.done_at or utcnow()
    db.session.flush()
    from ..journey import award_badges
    award_badges(e.user)
    notify(e.user_id, "notif.challenge_feedback", url_for("learning.challenge", challenge_id=e.challenge_id),
           title=e.challenge.title_en, title_ar=e.challenge.title_ar)
    db.session.commit()
    flash(t("flash.saved"), "success")
    return redirect(url_for("learning.challenge", challenge_id=e.challenge_id) + f"#entry-{e.id}")
