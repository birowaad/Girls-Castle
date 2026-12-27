"""All WTForms. Validator messages are translation keys; templates render t(error)."""
from flask_wtf import FlaskForm
from flask_wtf.file import FileField, FileAllowed
from wtforms import (
    StringField, PasswordField, BooleanField, SelectField, TextAreaField, IntegerField, DecimalField,
    DateField, DateTimeLocalField, SelectMultipleField, SubmitField,
)
from wtforms.validators import DataRequired, Email, Length, EqualTo, Optional, NumberRange, URL, ValidationError

from .models import LEVELS, BATCH_STATUSES, TOPIC_CATEGORIES, RESOURCE_CATEGORIES, ROLE_NAMES

REQ = DataRequired(message="v.required")
COUNTRIES = ["sudan", "egypt", "saudi", "uae", "qatar", "oman", "kuwait", "bahrain", "uk", "usa", "other"]
GOALS = ["confidence", "career", "study", "travel", "children", "social"]


def strong_password(form, field):
    p = field.data or ""
    if len(p) < 10 or p.lower() == p or not any(c.isdigit() for c in p):
        raise ValidationError("v.password_strength")


def clean_telegram(value):
    """'@name', 'name', 't.me/name' or a phone number ('+249…') -> 'name' / '+249…'. None if it is none of them."""
    import re
    v = (value or "").strip()
    v = re.sub(r"^(https?://)?(www\.)?(t|telegram)\.me/", "", v, flags=re.I).strip("/ ").lstrip("@")
    phone = re.sub(r"[\s\-()]", "", v)
    if re.fullmatch(r"(\+|00)\d{8,15}", phone):
        return "+" + phone.lstrip("+").removeprefix("00") if phone.startswith("00") else phone
    if re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{4,31}", v):
        return v
    return None


def telegram_handle(form, field):
    if (field.data or "").strip():
        clean = clean_telegram(field.data)
        if not clean:
            raise ValidationError("v.telegram")
        field.data = clean


class RegisterForm(FlaskForm):
    full_name = StringField("auth.full_name", validators=[REQ, Length(2, 120, message="v.length")])
    email = StringField("auth.email", validators=[REQ, Email(message="v.email"), Length(max=255)])
    password = PasswordField("auth.password", validators=[REQ, strong_password])
    confirm = PasswordField("auth.confirm", validators=[REQ, EqualTo("password", message="v.match")])
    country = SelectField("auth.country", choices=[(c, f"country.{c}") for c in COUNTRIES], validators=[REQ])
    preferred_language = SelectField("auth.pref_lang", choices=[("en", "English"), ("ar", "العربية")])
    english_level = SelectField("auth.level", choices=[(lv, f"level.{lv}") for lv in LEVELS])
    goals = SelectMultipleField("auth.goals", choices=[(g, f"goal.{g}") for g in GOALS], validators=[Optional()])
    program_interest = SelectField("auth.program_interest", coerce=int, validators=[Optional()])
    adult = BooleanField("auth.adult", validators=[DataRequired(message="v.adult")])
    woman = BooleanField("auth.confirm_woman", validators=[DataRequired(message="v.woman")])
    guidelines = BooleanField("auth.accept_guidelines", validators=[DataRequired(message="v.guidelines")])
    telegram_username = StringField("auth.telegram", validators=[DataRequired(message="v.telegram_required"), Length(max=64), telegram_handle])
    a11y_mode = BooleanField("a11y.mode_label")


class GoogleCompleteForm(FlaskForm):
    """The rest of the sign-up after Google: Google gives name and email only, so the women-only and age
    confirmations are still asked here and checked on the server."""
    full_name = StringField("auth.full_name", validators=[REQ, Length(2, 120, message="v.length")])
    country = SelectField("auth.country", choices=[(c, f"country.{c}") for c in COUNTRIES], validators=[REQ])
    preferred_language = SelectField("auth.pref_lang", choices=[("en", "English"), ("ar", "العربية")])
    english_level = SelectField("auth.level", choices=[(lv, f"level.{lv}") for lv in LEVELS])
    goals = SelectMultipleField("auth.goals", choices=[(g, f"goal.{g}") for g in GOALS], validators=[Optional()])
    program_interest = SelectField("auth.program_interest", coerce=int, validators=[Optional()])
    adult = BooleanField("auth.adult", validators=[DataRequired(message="v.adult")])
    woman = BooleanField("auth.confirm_woman", validators=[DataRequired(message="v.woman")])
    guidelines = BooleanField("auth.accept_guidelines", validators=[DataRequired(message="v.guidelines")])
    telegram_username = StringField("auth.telegram", validators=[DataRequired(message="v.telegram_required"), Length(max=64), telegram_handle])
    a11y_mode = BooleanField("a11y.mode_label")


class LoginForm(FlaskForm):
    email = StringField("auth.email", validators=[REQ, Email(message="v.email")])
    password = PasswordField("auth.password", validators=[REQ])
    remember = BooleanField("auth.remember")


class ResetRequestForm(FlaskForm):
    email = StringField("auth.email", validators=[REQ, Email(message="v.email")])


class ResetPasswordForm(FlaskForm):
    password = PasswordField("auth.new_password", validators=[REQ, strong_password])
    confirm = PasswordField("auth.confirm", validators=[REQ, EqualTo("password", message="v.match")])


class ProfileForm(FlaskForm):
    full_name = StringField("auth.full_name", validators=[REQ, Length(2, 120, message="v.length")])
    country = SelectField("auth.country", choices=[(c, f"country.{c}") for c in COUNTRIES])
    preferred_language = SelectField("auth.pref_lang", choices=[("en", "English"), ("ar", "العربية")])
    # required for members (the course team follows up with her there); see auth.profile
    telegram_username = StringField("auth.telegram", validators=[Length(max=64), telegram_handle])
    goals = SelectMultipleField("auth.goals", choices=[(g, f"goal.{g}") for g in GOALS], validators=[Optional()])
    weekly_goal_sessions = IntegerField("member.weekly_goal", validators=[Optional(), NumberRange(1, 14, message="v.range")])
    bio = TextAreaField("auth.bio", validators=[Optional(), Length(max=600, message="v.length")])
    occupation = StringField("profile.occupation", validators=[Optional(), Length(max=80, message="v.length")])
    city = StringField("profile.city", validators=[Optional(), Length(max=80, message="v.length")])
    open_to_partners = BooleanField("profile.open_partners")
    weekly_goal_minutes = SelectField("journey.goal_label", coerce=int, default=60,
                                      choices=[(m, f"journey.goal_{m}") for m in (30, 60, 90, 120, 180, 300)])
    a11y_mode = BooleanField("a11y.mode_label")
    show_on_honor = BooleanField("honor.show_label", default=True)
    show_progress = BooleanField("mates.label")


class PostForm(FlaskForm):
    body = TextAreaField("community.your_post", validators=[REQ, Length(2, 3000, message="v.length")])


class CommentForm(FlaskForm):
    body = TextAreaField("community.your_comment", validators=[REQ, Length(1, 1000, message="v.length")])


class ReportForm(FlaskForm):
    reason = StringField("community.report_reason", validators=[REQ, Length(3, 300, message="v.length")])


class ProgressForm(FlaskForm):
    kind = SelectField("member.activity_kind", choices=[("activity", "member.kind.activity"), ("speaking", "member.kind.speaking"), ("goal", "member.kind.goal")])
    note = StringField("member.activity_note", validators=[REQ, Length(2, 300, message="v.length")])


# ---------- admin ----------
class ProgramForm(FlaskForm):
    slug = StringField("admin.slug", validators=[REQ, Length(2, 80)])
    name_en = StringField("admin.name_en", validators=[REQ, Length(max=120)])
    name_ar = StringField("admin.name_ar", validators=[REQ, Length(max=120)])
    summary_en = TextAreaField("admin.summary_en", validators=[Optional()])
    summary_ar = TextAreaField("admin.summary_ar", validators=[Optional()])
    focus_en = TextAreaField("admin.focus_en", validators=[Optional()])
    focus_ar = TextAreaField("admin.focus_ar", validators=[Optional()])
    levels = SelectMultipleField("admin.levels", choices=[(lv, f"level.{lv}") for lv in LEVELS], validators=[REQ])
    duration_weeks = IntegerField("admin.duration", validators=[Optional(), NumberRange(1, 52)])
    sort_order = IntegerField("admin.sort", validators=[Optional()])
    is_published = BooleanField("admin.published", default=True)
    tower = SelectField("t2c.admin_tower", coerce=int, default=1, choices=[(1, "t2c.admin_tower1"), (2, "t2c.admin_tower2")],
                        description="t2c.admin_tower_help")
    contact_url = StringField("admin.contact_url", validators=[Optional(), Length(max=500)],
                              description="admin.contact_url_help")


class BatchForm(FlaskForm):
    program_id = SelectField("admin.program", coerce=int)
    name = StringField("admin.batch_name", validators=[REQ, Length(max=80)])
    start_date = DateField("admin.start_date", validators=[REQ])
    end_date = DateField("admin.end_date", validators=[REQ])
    instructor_id = SelectField("admin.instructor", coerce=int)
    capacity = IntegerField("admin.capacity", validators=[REQ, NumberRange(1, 500, message="v.range")])
    remaining_seats = IntegerField("admin.remaining_seats", validators=[Optional(), NumberRange(0, 500, message="v.range")],
                                   description="admin.remaining_seats_help")
    price = DecimalField("admin.seat_price", validators=[Optional(), NumberRange(0, 9999, message="v.range")],
                         description="admin.seat_price_help")
    discount_percent = IntegerField("admin.seat_discount", validators=[Optional(), NumberRange(0, 100, message="v.range")],
                                    description="admin.seat_discount_help")
    schedule_note = StringField("admin.schedule", validators=[Optional(), Length(max=200)])
    meeting_url = StringField("admin.meeting_url", validators=[Optional(), URL(message="v.url")])
    status = SelectField("admin.status", choices=[(s, f"status.{s}") for s in BATCH_STATUSES])

    def validate_end_date(self, field):
        if self.start_date.data and field.data and field.data < self.start_date.data:
            raise ValidationError("v.end_after_start")

    def validate_remaining_seats(self, field):
        # the batch being edited sets self._enrolled so the remaining count can't exceed free seats
        if field.data is None or self.capacity.data is None:
            return
        if field.data > self.capacity.data - getattr(self, "_enrolled", 0):
            raise ValidationError("v.remaining_too_many")


class SessionForm(FlaskForm):
    title = StringField("admin.session_title", validators=[REQ, Length(max=160)])
    topic = StringField("admin.topic", validators=[Optional(), Length(max=200)])
    starts_at = DateTimeLocalField("admin.starts_at", format="%Y-%m-%dT%H:%M", validators=[REQ])
    duration_minutes = IntegerField("admin.duration_min", validators=[Optional(), NumberRange(10, 300)])
    meeting_url = StringField("admin.meet_link", validators=[Optional(), URL(message="v.url")])
    materials = FileField("admin.materials", validators=[FileAllowed(["pdf", "docx", "pptx", "png", "jpg", "jpeg"], "v.file_type")])
    notes = TextAreaField("admin.notes", validators=[Optional()])
    notes_published = BooleanField("admin.publish_notes")
    notify_members = BooleanField("admin.notify_members", default=True)


class ResourceForm(FlaskForm):
    category = SelectField("learning.category", choices=[(c, f"res.{c}") for c in RESOURCE_CATEGORIES])
    title_en = StringField("admin.title_en", validators=[REQ, Length(max=200)])
    title_ar = StringField("admin.title_ar", validators=[REQ, Length(max=200)])
    description_en = TextAreaField("admin.desc_en", validators=[Optional()])
    description_ar = TextAreaField("admin.desc_ar", validators=[Optional()])
    program_id = SelectField("admin.program_optional", coerce=int)
    external_url = StringField("admin.external_url", validators=[Optional(), URL(message="v.url")])
    file = FileField("admin.file", validators=[FileAllowed(["pdf", "docx", "pptx", "png", "jpg", "jpeg", "mp3", "m4a"], "v.file_type")])


class TopicForm(FlaskForm):
    category = SelectField("community.category", choices=[(c, f"cat.{c}") for c in TOPIC_CATEGORIES])
    kind = SelectField("admin.kind", choices=[("announcement", "kind.announcement")])
    title_en = StringField("admin.title_en", validators=[REQ, Length(max=200)])
    title_ar = StringField("admin.title_ar", validators=[REQ, Length(max=200)])
    prompt_en = TextAreaField("admin.prompt_en", validators=[Optional()])
    prompt_ar = TextAreaField("admin.prompt_ar", validators=[Optional()])


class FeedbackForm(FlaskForm):
    fluency = IntegerField("feedback.fluency", validators=[REQ, NumberRange(1, 5, message="v.range")])
    vocabulary = IntegerField("feedback.vocabulary", validators=[REQ, NumberRange(1, 5, message="v.range")])
    confidence = IntegerField("feedback.confidence", validators=[REQ, NumberRange(1, 5, message="v.range")])
    comment = TextAreaField("feedback.comment", validators=[Optional(), Length(max=1500)])


class RoleForm(FlaskForm):
    role = SelectField("admin.role", choices=[(r, f"role.{r}") for r in ROLE_NAMES])


class InstructorForm(FlaskForm):
    display_name = StringField("admin.display_name", validators=[REQ, Length(max=120)])
    user_email = StringField("admin.user_email", validators=[Optional(), Email(message="v.email")])
    bio_en = TextAreaField("admin.bio_en", validators=[Optional()])
    bio_ar = TextAreaField("admin.bio_ar", validators=[Optional()])


class AdminMemberForm(FlaskForm):
    """Admin > Members: add a member by hand or correct her details. The password is optional: left empty, the
    team gets a 48-hour link to send her so she chooses it herself."""
    full_name = StringField("auth.full_name", validators=[REQ, Length(2, 120, message="v.length")])
    email = StringField("auth.email", validators=[REQ, Email(message="v.email"), Length(max=255)])
    telegram_username = StringField("auth.telegram", validators=[Optional(), Length(max=64), telegram_handle])
    country = SelectField("auth.country", choices=[(c, f"country.{c}") for c in COUNTRIES])
    english_level = SelectField("auth.level", choices=[(lv, f"level.{lv}") for lv in LEVELS])
    preferred_language = SelectField("auth.pref_lang", choices=[("ar", "العربية"), ("en", "English")])
    role = SelectField("admin.role", choices=[(r, f"role.{r}") for r in ROLE_NAMES], default="member")
    password = PasswordField("acct.password_optional", validators=[Optional(), strong_password])


class ConfirmForm(FlaskForm):
    """Empty form used for CSRF-protected POST buttons."""
    submit = SubmitField("ok")
