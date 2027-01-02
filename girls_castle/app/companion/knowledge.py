"""The map of the platform for the companion: which pages exist. Keep this in step with the site when pages move.

PAGES: path -> (Arabic label, English label). Only these paths can appear as buttons under her answers.
GUIDE: the pages in a few words, for the AI. The detailed answers are in articles.py.
"""

PAGES = {
    "/guest": ("جولة الضيفة", "Guest tour"),
    "/start": ("ابدئي من هنا", "Start here"),
    "/placement/": ("اختبار تحديد المستوى", "Placement test"),
    "/events/": ("الفعاليات ونادي الخميس", "Events & Thursday club"),
    "/practice/": ("غرف المحادثة الصوتية", "Voice practice rooms"),
    "/programs/": ("الدورات", "Courses"),
    "/coach/": ("مدرّبة المحادثة", "Speaking coach"),
    "/book-club/": ("نادي الكتاب", "Book Club"),
    "/my-castle/": ("قلعتي", "My Castle"),
    "/my-castle/founding": ("رابط العضوية المؤسِّسة", "Founding-member link"),
    "/my-castle/members": ("العضوات", "Members"),
    "/membership": ("العضوية والاشتراك", "Membership"),
    "/auth/profile": ("إعدادات حسابي", "My settings"),
    "/auth/register": ("إنشاء حساب", "Create an account"),
    "/auth/login": ("تسجيل الدخول", "Sign in"),
    "/how-it-works": ("كيف تعمل المنصة", "How it works"),
    "/guidelines": ("الترحيب والقواعد", "Welcome & rules"),
    "/guide": ("دليل القلعة المصوّر", "The castle guide"),
    "/level": ("اختبار المستوى بلا حساب", "Level test without an account"),
    "/app": ("تثبيت التطبيق", "Install the app"),
    "/community/": ("مجتمع القلعة", "Castle community"),
    "/courses/mine": ("كورساتي", "My courses"),
    "/my-castle/plan": ("خطتي", "My plan"),
    "/my-castle/done": ("ما أنجزتِه", "What you finished"),
    "/my-castle/clinic": ("عيادة القواعد والنطق", "Grammar & pronunciation clinic"),
    "/my-castle/streak": ("حماسي", "My streaks"),
    "/my-castle/ranking": ("ترتيب النقاط", "Points ranking"),
    "/my-castle/honor": ("لوحة الشرف", "Wall of honour"),
    "/my-castle/suggest": ("صفحة الاقتراحات", "Suggestions"),
}
# pages a visitor without an account cannot open
MEMBERS_ONLY = {p for p in PAGES if p.startswith(("/my-castle", "/coach", "/community", "/courses", "/practice", "/auth/profile",
                                                  "/placement"))}

GUIDE = """Girls' Castle is a women-only community for practising spoken English, with courses by Miss Ibtihal.
Pages (use these exact paths in "links"):
- /start : first steps for a new member.
- /guest : guest tour for a visitor who only wants to look around: no account needed; a sample of what members see, a small exercise, and what an account adds.
- /auth/register : create an account (it starts with a free period with full access). /auth/login : sign in (email or Google).
- /level : the same speaking test on a public page that opens without an account; the result suggests the course that fits, and is saved when she signs up (kept 7 days). This is the link to send to a friend.
- /placement/ : speaking-only placement test, about 5 minutes with the microphone (a question, a picture to describe, four sentences to repeat, a story or opinion; the result is an automatic CEFR estimate with feedback; no trainer reviews it). Allow the microphone when the browser asks. Result appears in her profile.
- /events/ : scheduled practice discussions and official events, including the Thursday English Club (open to guests). Press "I'll join" (RSVP) on an event; the voice room opens 15 minutes before the start. Reminders can come by Telegram.
- /community/ : the castle community, one place for all members to talk, with replies and reactions. Students of a paid course and members with an active membership can also announce their own events there; writing in the name of a course group is optional.
- /practice/ : voice practice rooms; the camera is optional and off on joining. The host or trainer can show a lesson everyone watches together, and members can share a screen from a computer. Open a room or enter one, press "Join voice", allow the microphone; mute/unmute button; text chat beside it. Time spent talking with others counts towards her practice time and badges.
- /programs/ : courses. Each course has lessons (videos, voice notes, PDFs with a readable text version) and live sessions; finishing a course gives a certificate.
- /coach/ : the speaking coach: a daily speaking challenge, she writes or speaks, the coach answers with one tip. Builds a daily streak.
- /my-castle/streak : her streaks (days in a row in the castle, and days in a row of course tasks), celebrations at 7, 14, 21, 30... days, and winning back a missed day with castle points. She can also invite a friend to keep the streak together for 7, 14 or 21 days, with a cheer and a small challenge a day. The flame at the top of every page opens it.
- /my-castle/honor : the wall of honour: a weekly goal for the whole castle, the top castle members, one group for each running course (names only of students who agreed), a daily 👏 for a member, and celebrated achievements. Each name shows points and practice hours, and the lists can be ordered by either. A course student agrees to show her points and hours, or hides them, in her course's box there.
- /my-castle/ranking : castle points ranking: the whole castle (this month / all time) and her own course. She can hide her name.
- /book-club : the Book Club. Members read an English book together on a schedule (chapters with read-by dates), follow the PDF on the platform, mark parts as read and join voice-room discussions about each part. Also short graded reads (A1-B2) with read-aloud, glossary and questions, free for guests.
- /my-castle/ : her dashboard: practice time this week/month/total, weekly goal, streak, badges, title, notifications.
- /my-castle/members : find other members and add friends / speaking partners.
- /my-castle/founding : founding-member offer (until {founding_until}): she shares her personal link; when {visits} different people open it she becomes a founding member: full access for {paid_period} if she has a confirmed seat in a paid course, {others_period} for every other member; plus a permanent gold «مؤسِّسة» (Founder) title, a lifelong {discount}% discount and a line on her certificates.
- /membership : {plans_line}
- /auth/profile : settings: name, language, Telegram reminders, weekly practice goal, accessibility mode.
Accessibility mode (button with the person icon at the top of every page, or in settings): larger text, high contrast, no motion, read-aloud buttons with a female voice, and the text version of PDFs opened by default. Screen readers are supported.
Titles (ranks) grow with time in the castle and contribution: قادمة جديدة (Newcomer), ساكنة القلعة (Castle Resident), صوت القلعة (Voice of the Castle), فارسة الكلمة (Knight of the Word), أميرة القلعة (Castle Princess), ملكة القلعة (Castle Queen).
Badges: first session, 5 and 10 sessions/events, 5 community posts or comments, 10 learning activities, 1 / 10 / 50 practice hours, founding member, and speaking confidence (given by a trainer).
Contact for anything you cannot solve: the button «أرسلي سؤالي للفريق» ("Send my question to the team") under your answer."""

PLANS_OPEN = "a free membership for committed members, plus paid plans and prices; payment is arranged with the team, then an admin activates the plan."
PLANS_CLOSED = ("a free membership for committed members: one month, renewed by itself for the next month when she joins {events} "
                "and enters {rooms} in the month, on any days (at least 5 minutes of voice each time; "
                "her progress is on /my-castle/). {start} The other paid plans are closed for now: never quote their prices. The page "
                "also describes the paid Speaking Course, levels 1 and 2.")
START_MONTH = "A new account gets the month at once when she signs up."
START_ASK = "She asks Ms. Ibtihal for it on Telegram."
