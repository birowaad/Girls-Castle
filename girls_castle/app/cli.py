"""Flask CLI commands: init-roles, create-admin, seed (development sample data only)."""
import os
from datetime import date, timedelta

import click

from .extensions import db
from .models import (Role, User, MemberProfile, Instructor, Program, Batch, Enrollment, Session, Attendance,
                     DiscussionTopic, Post, Comment, LearningResource, Achievement, ROLE_NAMES, SUPER_ADMIN, TRAINER, MEMBER)
from .models.base import utcnow

# (code, name en, name ar, how to earn it en, how to earn it ar). Texts are refreshed on every deploy (flask init-roles).
ACHIEVEMENTS = [
    ("first_session", "First Session", "أول جلسة", "Take part in your first live session or castle event.",
     "شاركي في أول جلسة مباشرة أو فعالية في القلعة."),
    ("active_participant", "Active Participant", "مشاركة فعّالة", "Take part in 5 live sessions or events.",
     "شاركي في 5 جلسات مباشرة أو فعاليات."),
    ("speaking_confidence", "Speaking Confidence", "ثقة في الحديث", "Given by your trainer when you speak with confidence.",
     "تمنحها المدرّبة عندما تتحدّثين بثقة."),
    ("consistency_champion", "Consistency Champion", "بطلة الاستمرارية", "Take part in 10 live sessions or events.",
     "شاركي في 10 جلسات مباشرة أو فعاليات."),
    ("discussion_contributor", "Discussion Contributor", "مساهِمة في النقاش", "Write 5 posts or comments in the community.",
     "اكتبي 5 مشاركات أو تعليقات في المجتمع."),
    ("learning_milestone", "Learning Milestone", "إنجاز تعليمي",
     "Complete 10 learning activities (daily coach challenges and logged practice).",
     "أكملي 10 أنشطة تعليمية (تحديات المدرّبة اليومية والتدريب الذي تسجّلينه)."),
    ("speaking_hour_1", "First Speaking Hour", "أول ساعة حديث", "Practise for 1 hour in voice rooms, live sessions and events.",
     "تدرّبي ساعة واحدة في الغرف الصوتية والجلسات المباشرة والفعاليات."),
    ("speaking_hours_10", "10 Speaking Hours", "10 ساعات حديث", "Practise for 10 hours in voice rooms, live sessions and events.",
     "تدرّبي 10 ساعات في الغرف الصوتية والجلسات المباشرة والفعاليات."),
    ("speaking_hours_50", "50 Speaking Hours", "50 ساعة حديث", "Practise for 50 hours in voice rooms, live sessions and events.",
     "تدرّبي 50 ساعة في الغرف الصوتية والجلسات المباشرة والفعاليات."),
    ("complete_profile", "Distinguished Profile", "ملف شخصي مميز",
     "Fill in your whole profile: photo, a few words about you, country, city, work or studies, interests, Telegram, and the placement test.",
     "أكملي ملفك الشخصي كاملًا: الصورة، نبذة عنكِ، الدولة، المدينة، العمل أو الدراسة، الاهتمامات، تيليجرام، واختبار تحديد المستوى."),
    ("challenge_champion", "Challenge Champion", "بطلة التحديات",
     "Finish 3 weekly or monthly challenges in the free courses.",
     "أكملي 3 تحديات أسبوعية أو شهرية في الكورسات المجانية."),
    ("founding_member", "Founding Member", "عضوة مؤسِّسة",
     "Share your castle link during the launch weeks so enough friends open it.",
     "شاركي رابطك الخاص في أسابيع الإطلاق حتى يفتحه عدد كافٍ من صديقاتك."),
]


def ensure_reference_data():
    for name in ROLE_NAMES:
        if not Role.query.filter_by(name=name).first():
            db.session.add(Role(name=name))
    for code, en, ar, den, dar in ACHIEVEMENTS:
        a = Achievement.query.filter_by(code=code).first()
        if not a:
            db.session.add(Achievement(code=code, name_en=en, name_ar=ar, description_en=den, description_ar=dar))
        else:
            a.name_en, a.name_ar, a.description_en, a.description_ar = en, ar, den, dar
    db.session.commit()


def make_user(email, name, role, password, level="B1-B2", country="sudan", lang="en"):
    user = User.query.filter_by(email=email).first()
    if user:
        return user
    user = User(email=email, full_name=name, role=Role.query.filter_by(name=role).first(), preferred_language=lang)
    user.set_password(password)
    user.profile = MemberProfile(country=country, english_level=level, accepted_guidelines=True, learning_goals="confidence")
    db.session.add(user)
    return user


PROGRAMS = [
    ("beginner-castle", "Beginner Castle", "قلعة المبتدئات", "A1-A2", 8,
     "Build your foundation and your confidence, with explanations in Arabic when you need them.",
     "ابني الأساس والثقة، مع شرح بالعربي عند الحاجة.",
     "Basic vocabulary\nEveryday expressions\nSimple conversations\nSpeaking confidence",
     "المفردات الأساسية\nالتعبيرات اليومية\nمحادثات بسيطة\nالثقة في الحديث"),
    ("speaking-course", "Speaking Course", "دورة المحادثة", "B1-B2", 6,
     "Our flagship programme: guided conversations that turn what you know into fluent, natural speech.",
     "البرنامج الرئيسي: محادثات موجّهة تحوّل ما تعرفينه إلى كلام طليق وطبيعي.",
     "Fluency\nNatural expressions\nGuided conversations\nDiscussion skills\nStorytelling",
     "الطلاقة\nالتعبيرات الطبيعية\nمحادثات موجّهة\nمهارات النقاش\nسرد القصص"),
    ("advanced-castle", "Advanced Castle", "القلعة المتقدمة", "B2-C1", 8,
     "Advanced communication for presentations, debate and professional life.",
     "تواصل متقدم للعروض والمناظرات والحياة المهنية.",
     "Advanced communication\nPresentations\nCritical thinking\nDebates\nProfessional English",
     "التواصل المتقدم\nالعروض التقديمية\nالتفكير النقدي\nالمناظرات\nالإنجليزية المهنية"),
    ("storytelling-club", "Storytelling Club", "نادي القصص", "A1-A2,B1-B2", 4,
     "Share your experiences and learn to tell stories naturally.",
     "شاركي تجاربك وتعلّمي سرد القصص بطريقة طبيعية.",
     "Sharing personal experiences\nNarrating events\nExpressing emotions and ideas\nCommunication skills",
     "مشاركة التجارب الشخصية\nسرد الأحداث\nالتعبير عن المشاعر والأفكار\nمهارات التواصل"),
    ("think-and-share", "Think & Share", "فكّري وشاركي", "B1-B2,B2-C1", 4,
     "Meaningful discussions that grow your English and your self-awareness.",
     "نقاشات هادفة تنمّي إنجليزيتك ووعيك بذاتك.",
     "Meaningful discussions\nExchanging opinions\nSocial intelligence\nEmotional intelligence\nSelf-awareness\nPersonal development",
     "نقاشات هادفة\nتبادل الآراء\nالذكاء الاجتماعي\nالذكاء العاطفي\nالوعي الذاتي\nالتطوير الشخصي"),
    ("debate-club", "Debate Club", "نادي المناظرة", "B2-C1", 4,
     "Build arguments and disagree respectfully, in English.",
     "ابني الحجج واختلفي باحترام، بالإنجليزية.",
     "Constructing arguments\nExpressing opinions\nRespectful disagreement\nCritical thinking",
     "بناء الحجج\nالتعبير عن الرأي\nالاختلاف باحترام\nالتفكير النقدي"),
    ("speaking-course-2", "Speaking Course 2", "دورة المحادثة 2", "B2-C1", 6,
     "The next step after the Speaking Course: longer turns, richer expressions.",
     "الخطوة التالية بعد دورة المحادثة: حديث أطول وتعبيرات أغنى.",
     "Extended speaking\nIdioms in context\nPersuasion", "الحديث المطوّل\nالتعابير في سياقها\nالإقناع"),
]

TOPICS = [
    ("personal_development", "A habit that changed my life", "عادة غيّرت حياتي", "Which small habit made a big difference for you?", "ما العادة الصغيرة التي صنعت فرقًا كبيرًا لديك؟"),
    ("relationships", "What makes a friendship last?", "ما الذي يجعل الصداقة تدوم؟", "Describe a friendship that has lasted for years.", "صفي صداقة استمرت سنوات."),
    ("modern_motherhood", "Motherhood today", "الأمومة اليوم", "How is motherhood different from our mothers' time?", "كيف تختلف الأمومة عن زمن أمهاتنا؟"),
    ("self_awareness", "When do you feel most yourself?", "متى تشعرين أنكِ على طبيعتك؟", "Share a moment when you felt completely yourself.", "شاركي لحظة شعرتِ فيها أنكِ على طبيعتك تمامًا."),
    ("emotional_intelligence", "Handling a difficult conversation", "إدارة حوار صعب", "How do you stay calm when you disagree?", "كيف تحافظين على هدوئك عند الاختلاف؟"),
    ("social_intelligence", "Reading the room", "قراءة الأجواء", "How do you know when to speak and when to listen?", "كيف تعرفين متى تتحدثين ومتى تستمعين؟"),
    ("lifestyle", "My perfect weekend", "عطلتي المثالية", "Describe your perfect weekend in five sentences.", "صفي عطلتك المثالية في خمس جمل."),
    ("culture_society", "Social media: closer or further apart?", "التواصل الاجتماعي: يقرّبنا أم يبعدنا؟", "Give your opinion with two reasons.", "عبّري عن رأيك مع سببين."),
    ("speaking_practice", "Introduce yourself in one minute", "عرّفي بنفسك في دقيقة", "Write what you would say, then say it aloud.", "اكتبي ما ستقولينه ثم قوليه بصوت عالٍ."),
]


def register_cli(app):
    @app.cli.command("export-data")
    @click.argument("path", default=lambda: f"girls-castle-backup-{date.today().isoformat()}.jsonl.gz")
    def export_data_cmd(path):
        """Write a full backup of every table (pictures and recordings included) to a gzip file."""
        from .backup import export_data
        with open(path, "wb") as fh:
            counts = export_data(fh)
        click.echo(f"Saved {sum(counts.values())} rows from {len(counts)} tables to {path}. Keep this file private.")

    @app.cli.command("import-data")
    @click.argument("path")
    @click.option("--wipe", is_flag=True, help="Delete every row in this database first.")
    def import_data_cmd(path, wipe):
        """Restore a backup made by export-data into this database (run `flask db upgrade` first)."""
        from .backup import import_data, existing_rows
        if wipe and existing_rows():
            click.confirm(f"Delete everything in {db.engine.url.render_as_string(hide_password=True)} and restore {path}?",
                          abort=True)
        try:
            counts = import_data(path, wipe=wipe)
        except ValueError as exc:
            raise click.ClickException(str(exc))
        click.echo(f"Restored {sum(counts.values())} rows into {len(counts)} tables.")

    @app.cli.command("send-reminders")
    def send_reminders():
        """Send due session reminders once (for a Render Cron Job, if you prefer that to the background loop)."""
        from .telegram.reminders import run_due_reminders
        from .telegram import bot
        with app.test_request_context(base_url=bot.site_url() or "http://localhost"):
            click.echo(f"Reminders sent: {run_due_reminders()}")

    @app.cli.command("absence-nudges")
    @click.option("--force", is_flag=True, help="Send now, outside the evening window.")
    def absence_nudges(force):
        """Send today's warm absence messages to course students (also run by the background loop)."""
        from .telegram.absence import run_absence_nudges, welcome_back
        from .telegram import bot
        with app.test_request_context(base_url=bot.site_url() or "http://localhost"):
            click.echo(f"Absence messages: {run_absence_nudges(force=force)}, welcome-backs: {welcome_back()}")

    @app.cli.command("task-nudges")
    def task_nudges():
        """Run one round of the daily task messages (also run by the background loop)."""
        from .telegram.task_nudges import run_task_nudges
        from .telegram import bot
        with app.test_request_context(base_url=bot.site_url() or "http://localhost"):
            click.echo(f"Task messages: {run_task_nudges()}")

    @app.cli.command("events-generate")
    @click.option("--days", default=7, show_default=True)
    def events_generate(days):
        """Create the coming days' events from the active event templates (safe to re-run)."""
        from .events.generate import generate
        click.echo(f"Created {generate(days)} events.")

    @app.cli.command("challenges-generate")
    def challenges_generate():
        """Create this week's and next week's challenge drafts from the fixed schedule (safe to re-run)."""
        from .challenge_schedule import ensure_upcoming
        click.echo(f"Created {ensure_upcoming()} challenge drafts.")

    @app.cli.command("purge-recordings")
    def purge_recordings():
        """Delete course voice recordings 30 days after the student's batch ended."""
        from .courses.recording import purge_old
        click.echo(f"Deleted {purge_old()} recordings.")

    @app.cli.command("telegram-webhook")
    def telegram_webhook():
        """Register the bot webhook with Telegram (also done automatically by the web workers)."""
        from .telegram import bot
        click.echo("ok" if bot.enabled() and bot.set_webhook() else "Set TELEGRAM_BOT_TOKEN, TELEGRAM_BOT_USERNAME and SITE_URL first.")

    @app.cli.command("init-roles")
    def init_roles():
        """Create roles and achievement definitions (safe to re-run)."""
        ensure_reference_data()
        click.echo("Roles and achievements ready.")

    @app.cli.command("create-admin")
    @click.option("--email", default=lambda: os.environ.get("ADMIN_EMAIL"))
    @click.option("--name", default="Castle Admin")
    @click.option("--password", default=lambda: os.environ.get("ADMIN_PASSWORD"))
    def create_admin(email, name, password):
        """Create (or promote) the super admin account.

        Safe to run on every deploy: an existing account keeps its password, unless ADMIN_RESET_PASSWORD=1 is set,
        which sets it to ADMIN_PASSWORD on the next start (remove that variable again afterwards)."""
        # Values pasted into a dashboard often carry a stray space or line break; the login form strips the email too.
        email = (email or "").strip().lower()
        password = (password or "").strip()
        if not email or not password:
            raise click.UsageError("Provide --email and --password or set ADMIN_EMAIL / ADMIN_PASSWORD.")
        ensure_reference_data()
        user = User.query.filter_by(email=email).first()
        if user:
            user.role = Role.query.filter_by(name=SUPER_ADMIN).first()
            if os.environ.get("ADMIN_RESET_PASSWORD") == "1":
                user.set_password(password)
                click.echo(f"Super admin ready: {email} (password reset from ADMIN_PASSWORD; remove ADMIN_RESET_PASSWORD now)")
            else:
                click.echo(f"Super admin ready: {email} (existing account, password unchanged)")
        else:
            make_user(email, name, SUPER_ADMIN, password)
            click.echo(f"Super admin ready: {email} (new account, password from ADMIN_PASSWORD)")
        db.session.commit()

    @app.cli.command("seed")
    def seed():
        """Load DEVELOPMENT sample data (accounts use @example.dev). Never run in production."""
        ensure_reference_data()
        from .book_catalog import seed_catalog
        from .models import Book
        seed_catalog(db, Book)
        if Program.query.first():
            _seed_extras()
            click.echo("Programs already present; added any missing course content / events.")
            return
        pw = "Castle2026dev"
        trainer_u = make_user("trainer@example.dev", "Amna Trainer (sample)", TRAINER, pw)
        members = [make_user(f"member{i}@example.dev", n, MEMBER, pw, lv, c, lg) for i, (n, lv, c, lg) in enumerate([
            ("Sara Ahmed (sample)", "B1-B2", "egypt", "ar"), ("Mona Ali (sample)", "A1-A2", "sudan", "ar"),
            ("Hiba Osman (sample)", "B2-C1", "saudi", "en")], start=1)]
        db.session.flush()
        for m in members[:2]:  # two active members; member3 stays on the free trial
            m.membership_status, m.membership_plan = "active", "plus"
            m.membership_until = utcnow() + timedelta(days=365)
        ins = Instructor(display_name="Amna (sample trainer)", user=trainer_u,
                         bio_en="Speaking coach with 8 years of experience (sample data).",
                         bio_ar="مدرّبة محادثة بخبرة 8 سنوات (بيانات تجريبية).")
        ins2 = Instructor(display_name="Rania (sample trainer)", bio_en="Debate and presentation coach (sample).", bio_ar="مدرّبة مناظرة وعروض (تجريبي).")
        db.session.add_all([ins, ins2])
        progs = {}
        for i, (slug, en, ar, levels, weeks, sen, sar, fen, far) in enumerate(PROGRAMS):
            p = Program(slug=slug, name_en=en, name_ar=ar, levels=levels, duration_weeks=weeks, summary_en=sen,
                        summary_ar=sar, focus_en=fen, focus_ar=far, sort_order=i)
            db.session.add(p)
            progs[slug] = p
        db.session.flush()
        today = date.today()
        sc = progs["speaking-course"]
        batches = []
        for n, (offset, status) in enumerate([(-200, "completed"), (-150, "completed"), (-100, "completed"), (-20, "running"), (20, "open")], start=1):
            b = Batch(program=sc, name=f"Batch {n}", start_date=today + timedelta(days=offset),
                      end_date=today + timedelta(days=offset + 42), instructor=ins, capacity=12, status=status,
                      schedule_note="Sun & Wed · 8 pm (KSA)", meeting_url="https://meet.google.com/abc-defg-hij")
            db.session.add(b)
            batches.append(b)
        extra = [
            Batch(program=progs["speaking-course-2"], name="Batch 1", start_date=today + timedelta(days=30), end_date=today + timedelta(days=72),
                  instructor=ins, capacity=10, status="open", schedule_note="Mon · 9 pm (KSA)", meeting_url="https://meet.google.com/abc-defg-hij"),
            Batch(program=progs["beginner-castle"], name="Batch 1", start_date=today + timedelta(days=10), end_date=today + timedelta(days=66),
                  instructor=ins, capacity=12, status="open", schedule_note="Sat · 7 pm (KSA)", meeting_url="https://meet.google.com/abc-defg-hij"),
            Batch(program=progs["debate-club"], name="Batch 1", start_date=today + timedelta(days=14), end_date=today + timedelta(days=42),
                  instructor=ins2, capacity=8, status="open", schedule_note="Thu · 9 pm (KSA)"),
            Batch(program=progs["storytelling-club"], name="Batch 1", start_date=today - timedelta(days=7), end_date=today + timedelta(days=21),
                  instructor=ins, capacity=15, status="running", schedule_note="Tue · 8 pm (KSA)", meeting_url="https://meet.google.com/abc-defg-hij"),
        ]
        db.session.add_all(extra)
        db.session.flush()
        running = batches[3]
        for m in members:
            db.session.add(Enrollment(user=m, batch=running, status="active"))
        db.session.add(Enrollment(user=members[0], batch=extra[3], status="active"))
        now = utcnow().replace(minute=0, second=0, microsecond=0)
        titles = ["Introductions & icebreakers", "Talking about routines", "Telling a story", "Giving opinions",
                  "Agreeing politely", "Describing people", "Making plans", "Wrap-up conversation"]
        for i, title in enumerate(titles):
            s = Session(batch=running, title=title, topic=title, starts_at=now + timedelta(days=-18 + i * 4, hours=2),
                        meeting_url=running.meeting_url, duration_minutes=60)
            db.session.add(s)
            db.session.flush()
            if s.starts_at < now:
                for j, m in enumerate(members):
                    db.session.add(Attendance(session=s, user=m, status="absent" if (i + j) % 4 == 3 else "present", recorded_by_id=trainer_u.id))
        db.session.add(Session(batch=extra[3], title="A day I will never forget", topic="Storytelling",
                               starts_at=now + timedelta(days=2, hours=3), meeting_url=extra[3].meeting_url))
        admin_author = User.query.filter(User.role.has(name=SUPER_ADMIN)).first() or trainer_u
        for cat, ten, tar, pen, par in TOPICS:
            db.session.add(DiscussionTopic(category=cat, title_en=ten, title_ar=tar, prompt_en=pen, prompt_ar=par, created_by_id=admin_author.id))
        db.session.add(DiscussionTopic(category="speaking_practice", kind="challenge", title_en="Record a 1-minute voice note: a woman who inspires you",
                                       title_ar="سجّلي رسالة صوتية دقيقة واحدة: امرأة تلهمك", prompt_en="Share it in the Telegram group and reflect on it here.",
                                       prompt_ar="شاركيها في مجموعة تلغرام واكتبي هنا ما تعلّمتِه."))
        db.session.add(DiscussionTopic(category="culture_society", kind="announcement", title_en="English Club every Thursday",
                                       title_ar="نادي الإنجليزية كل خميس", prompt_en="Open to all levels. Link in your dashboard.",
                                       prompt_ar="مفتوح لكل المستويات. الرابط في لوحتك."))
        db.session.flush()
        first = DiscussionTopic.query.filter_by(kind="topic").first()
        post = Post(topic=first, author=members[0], body="Waking up 30 minutes earlier gave me quiet time to read in English every day.")
        db.session.add(post)
        db.session.flush()
        db.session.add(Comment(post=post, author=members[2], body="Love this! I started doing the same with podcasts."))
        for cat, en, ar, url in [
            ("expressions", "50 everyday expressions", "50 تعبيرًا يوميًا", "https://learnenglish.britishcouncil.org/"),
            ("listening", "BBC 6 Minute English", "برنامج BBC ست دقائق", "https://www.bbc.co.uk/learningenglish/english/features/6-minute-english"),
            ("speaking", "Self-introduction worksheet", "ورقة عمل: التعريف بالنفس", None),
        ]:
            db.session.add(LearningResource(category=cat, title_en=en, title_ar=ar, external_url=url,
                                            description_en="Sample resource.", description_ar="مورد تجريبي."))
        db.session.add(LearningResource(category="worksheets", title_en="Speaking Course week 1 worksheet", title_ar="ورقة عمل الأسبوع الأول",
                                        program_id=sc.id, description_en="Only for Speaking Course members (sample).",
                                        description_ar="لعضوات دورة المحادثة فقط (تجريبي)."))
        db.session.commit()
        _seed_extras()
        click.echo(f"Sample data loaded. Sample accounts: trainer@example.dev, member1-3@example.dev / password {pw}")


def _seed_extras():
    """Sample course content, a member-opened discussion and a practice room (development only)."""
    from datetime import timedelta as _td
    from .models import CourseModule, Lesson, Event, EventRSVP, PracticeRoom, RoomMember, FeaturedTopic
    if not FeaturedTopic.query.first():
        db.session.add_all([
            FeaturedTopic(eyebrow_en="December conversation topic", eyebrow_ar="موضوع محادثة ديسمبر", title_en="Book & Film Club!",
                          title_ar="نادي الكتب والأفلام!", text_en="Tell us about a story that stayed with you.",
                          text_ar="حدّثينا عن قصة بقيت في ذاكرتك.", button_en="Explore the topic", button_ar="استكشفي الموضوع",
                          link="/book-club/", art="film", position=1),
            FeaturedTopic(eyebrow_en="Weekly challenge", eyebrow_ar="تحدّي الأسبوع", title_en="Coffee chat: my morning routine",
                          title_ar="جلسة قهوة: روتيني الصباحي", text_en="Practise daily-life vocabulary with the coach.",
                          text_ar="تدرّبي على مفردات الحياة اليومية مع المدرّبة.", button_en="Start", button_ar="ابدئي",
                          link="/coach/", art="coffee", position=2),
        ])
    sc = Program.query.filter_by(slug="speaking-course").first()
    if sc and not CourseModule.query.filter_by(program_id=sc.id).first():
        m1 = CourseModule(program=sc, title_en="Week 1 · Breaking the ice", title_ar="الأسبوع 1 · كسر الحاجز", position=1)
        m2 = CourseModule(program=sc, title_en="Week 2 · Telling stories", title_ar="الأسبوع 2 · سرد القصص", position=2)
        db.session.add_all([m1, m2])
        db.session.add_all([
            Lesson(module=m1, kind="video", position=1, title_en="Welcome to the Speaking Course", title_ar="مرحبًا بك في دورة المحادثة",
                   video_url="https://www.youtube.com/watch?v=aqz-KE-bpKQ", body_en="Sample video (replace with your own).", body_ar="فيديو تجريبي (استبدليه بفيديو الكورس)."),
            Lesson(module=m1, kind="reading", position=2, title_en="Useful phrases for introductions", title_ar="عبارات مفيدة للتعريف بالنفس",
                   body_en="Nice to meet you.\nI'm originally from…\nIn my free time I…", body_ar="عبارات للتعريف بالنفس مع أمثلة."),
            Lesson(module=m1, kind="task", position=3, title_en="Task: introduce yourself in 5 sentences", title_ar="مهمة: عرّفي بنفسك في 5 جمل",
                   body_en="Write five sentences about yourself, then say them aloud.", body_ar="اكتبي خمس جمل عن نفسك ثم قوليها بصوت عالٍ."),
            Lesson(module=m2, kind="video", position=1, title_en="How to tell a short story", title_ar="كيف تحكين قصة قصيرة",
                   video_url="https://www.youtube.com/watch?v=aqz-KE-bpKQ", body_en="Sample video.", body_ar="فيديو تجريبي."),
            Lesson(module=m2, kind="task", position=2, title_en="Task: a day I will never forget", title_ar="مهمة: يوم لن أنساه",
                   body_en="Write your story using first, then, after that, finally.", body_ar="اكتبي قصتك مستخدمة first وthen وafter that وfinally."),
        ])
    admin = User.query.filter(User.role.has(name=SUPER_ADMIN)).first()
    if admin and not Event.query.filter_by(is_public=True).first():
        days = (3 - date.today().weekday()) % 7 or 7  # next Thursday
        start = (utcnow() + _td(days=days)).replace(hour=17, minute=0, second=0, microsecond=0)
        proom = PracticeRoom(title="English Club · Thursday", host_id=admin.id, capacity=40)
        db.session.add(proom)
        db.session.flush()
        db.session.add(Event(kind="official", is_public=True, title="English Club · every Thursday",
                             description="Open to everyone, members and guests. Topic announced in the Telegram channel.",
                             category="speaking_practice", starts_at=start, duration_minutes=60, capacity=40,
                             created_by_id=admin.id, room_id=proom.id))
    host = User.query.filter_by(email="member1@example.dev").first()
    if host and not Event.query.filter_by(kind="practice").first():
        room = PracticeRoom(title="Small talk at work", level="B1-B2", host_id=host.id, capacity=8)
        db.session.add(room)
        db.session.flush()
        db.session.add(RoomMember(room_id=room.id, user_id=host.id))
        ev = Event(kind="practice", title="Small talk at work", description="1. How do you start a conversation with a new colleague?\n2. Which topics are safe?",
                   category="speaking_practice", level="B1-B2", starts_at=utcnow() + _td(days=1, hours=2), capacity=8,
                   created_by_id=host.id, room_id=room.id)
        db.session.add(ev)
        db.session.flush()
        db.session.add(EventRSVP(event_id=ev.id, user_id=host.id))
    _seed_book_club(host)
    db.session.commit()


def _seed_book_club(host):
    """A sample club book (public domain, no PDF: admins upload one) with a 4-week schedule and a discussion."""
    from datetime import timedelta as _td
    from .models import Book, BookPart, Event, EventRSVP, PracticeRoom
    if Book.query.filter_by(kind="book", title="Alice's Adventures in Wonderland").first():
        return
    book = Book(kind="book", title="Alice's Adventures in Wonderland", author="Lewis Carroll", level="B1", status="reading",
                summary_en="A curious girl follows a white rabbit into a strange world where nothing makes sense.",
                summary_ar="فتاة فضولية تتبع أرنبًا أبيض إلى عالم غريب لا شيء فيه منطقي.",
                questions="Which character would you like to meet, and why?\nWhat does Wonderland teach Alice about growing up?",
                rights="public_domain", rights_note="Project Gutenberg #11 · public domain",
                external_url="https://www.gutenberg.org/ebooks/11")
    db.session.add(book)
    db.session.flush()
    today = utcnow().date()
    parts = []
    for i, (title, a, b) in enumerate([("Chapters 1–3", 1, 30), ("Chapters 4–6", 31, 62), ("Chapters 7–9", 63, 94),
                                       ("Chapters 10–12", 95, 124)]):
        parts.append(BookPart(book_id=book.id, position=i + 1, title=title, start_page=a, end_page=b,
                              read_by=today + _td(days=3 + 7 * i),
                              questions="What surprised you most in these chapters?\nFind three new words and use them in a sentence."))
    db.session.add_all(parts)
    db.session.flush()
    if host:
        room = PracticeRoom(title="Book Club: Alice · Chapters 1–3", level="B1-B2", host_id=host.id, capacity=8)
        db.session.add(room)
        db.session.flush()
        ev = Event(kind="practice", title="Book Club: Alice's Adventures in Wonderland · Chapters 1–3", level="B1-B2",
                   starts_at=utcnow() + _td(days=3, hours=1), capacity=8, created_by_id=host.id, room_id=room.id,
                   book_id=book.id, book_part_id=parts[0].id)
        db.session.add(ev)
        db.session.flush()
        db.session.add(EventRSVP(event_id=ev.id, user_id=host.id))
