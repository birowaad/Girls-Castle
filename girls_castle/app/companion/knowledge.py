"""What the companion knows about the platform. Keep this in step with the site when pages move.

PAGES: path -> (Arabic label, English label). Only these paths can appear as buttons under her answers.
FAQ: used when no AI key is set (or the AI is unreachable): keywords -> answer + pages.
"""

PAGES = {
    "/guest": ("جولة الضيفة", "Guest tour"),
    "/start": ("ابدئي من هنا", "Start here"),
    "/placement/": ("اختبار تحديد المستوى", "Placement test"),
    "/events/": ("الفعاليات ونادي الخميس", "Events & Thursday club"),
    "/practice/": ("غرف المحادثة الصوتية", "Voice practice rooms"),
    "/programs/": ("الدورات", "Courses"),
    "/coach/": ("مدرّبة المحادثة", "Speaking coach"),
    "/book-club": ("نادي الكتاب", "Book Club"),
    "/my-castle/": ("قلعتي", "My Castle"),
    "/my-castle/founding": ("رابط العضوية المؤسِّسة", "Founding-member link"),
    "/my-castle/members": ("العضوات", "Members"),
    "/membership": ("العضوية والاشتراك", "Membership"),
    "/auth/profile": ("إعدادات حسابي", "My settings"),
    "/auth/register": ("إنشاء حساب", "Create an account"),
    "/auth/login": ("تسجيل الدخول", "Sign in"),
    "/how-it-works": ("كيف تعمل المنصة", "How it works"),
    "/guidelines": ("الترحيب والقواعد", "Welcome & rules"),
}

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
- /my-castle/honor : the wall of honour: a weekly goal for the whole castle, the top castle members, one group for each running course (names only of students who agreed), a daily 👏 for a member, and celebrated achievements. A course student agrees to show her points, or hides them, in her course's box there.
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
Contact for anything you cannot solve: the team through the Telegram channel linked at the bottom of every page."""

PLANS_OPEN = "a free membership for committed members, plus paid plans and prices; payment is arranged with the team, then an admin activates the plan."
PLANS_CLOSED = ("a free membership for committed members: one month, renewed by itself for the next month when she joins {events} "
                "in the month and enters the practice rooms {rooms} every week (at least 5 minutes of voice each time; "
                "her progress is on /my-castle/). {start} The other paid plans are closed for now: never quote their prices. The page "
                "also describes the paid Speaking Course, levels 1 and 2.")
START_MONTH = "A new account gets the month at once when she signs up."
START_ASK = "She asks Ms. Ibtihal for it on Telegram."

# (keywords, answer ar, answer en, pages)
FAQ = [
    (("ضيفة", "كضيفة", "زائرة", "أتفرج", "اطلاع", "بدون حساب", "بدون تسجيل", "guest", "visitor", "look around", "without an account"),
     "تستطيعين التجوّل في القلعة كضيفة بلا حساب: ترين نموذجًا لصفحة العضوة ومهام اليوم والجلسات، وتجرّبين تمرينًا قصيرًا. وعندما تعجبك القلعة، أنشئي حسابك المجاني.",
     "You can tour the castle as a guest, no account needed: see a sample member page, daily tasks and sessions, and try a short exercise. When you like it, create your free account.",
     ["/guest", "/auth/register"]),
    (("مستوى", "مستواي", "اختبار", "تحديد", "placement", "level", "test"),
     "اختبار تحديد المستوى يكون بالميكروفون فقط: تسجّلين إجابات قصيرة بصوتك، ثم يظهر مستواك آليًا خلال دقيقة أو دقيقتين. اسمحي للمتصفح باستخدام الميكروفون عندما يسألك.",
     "The placement test uses only your microphone: you record short spoken answers, and your level appears automatically in a minute or two. Allow the microphone when the browser asks.",
     ["/placement/"]),
    (("جلسة", "جلسات", "انضم", "أنضم", "فعالية", "فعاليات", "الخميس", "نادي", "event", "session", "join", "club", "thursday"),
     "من صفحة الفعاليات اختاري الفعالية واضغطي «سأحضر». تفتح الغرفة الصوتية قبل البداية بـ15 دقيقة، ادخليها واضغطي «انضمّي للصوت» واسمحي بالميكروفون.",
     "On the Events page pick an event and press RSVP. The voice room opens 15 minutes before it starts: enter, press “Join voice” and allow the microphone.",
     ["/events/", "/practice/"]),
    (("غرفة", "صوت", "ميكروفون", "مايك", "كتم", "room", "voice", "mic", "microphone", "mute"),
     "في غرف المحادثة: ادخلي الغرفة، اضغطي «انضمّي للصوت» واسمحي للمتصفح بالميكروفون. زر الكتم يوقف صوتك مؤقتًا. إن لم يُسمع صوتك جرّبي إعادة تحميل الصفحة أو شبكة أقوى.",
     "In a practice room press “Join voice” and allow the microphone. The mute button pauses your voice. If nobody hears you, reload the page or try a stronger connection.",
     ["/practice/"]),
    (("مؤسس", "مؤسِّسة", "مؤسسة", "رابط", "مشاركة", "founding", "founder", "link", "share"),
     "عرض العضوية المؤسِّسة: شاركي رابطك الخاص، وعندما يفتحه عدد من الأشخاص المختلفين تصبحين عضوة مؤسِّسة: أشهر من الوصول الكامل، ولقب «مؤسِّسة» الذهبي للأبد، وخصم دائم.",
     "Founding-member offer: share your personal link; when enough different people open it you become a founding member: months of full access, the gold Founder title for good, and a lifelong discount.",
     ["/my-castle/founding"]),
    (("دورة", "دورات", "درس", "دروس", "كورس", "course", "lesson", "program"),
     "الدورات في صفحة الدورات، وكل دورة فيها دروس (فيديو، تسجيلات صوتية، ملفات PDF مع نسخة نصية) وجلسات مباشرة، وتحصلين على شهادة عند إكمالها.",
     "Courses are on the Courses page. Each has lessons (video, voice notes, PDFs with a text version) and live sessions, and a certificate at the end.",
     ["/programs/"]),
    (("اشتراك", "عضوية", "سعر", "أسعار", "دفع", "تجربة", "membership", "price", "pay", "trial", "plan"),
     "عند التسجيل تحصلين على فترة مجانية بوصول كامل، ومدتها مكتوبة في صفحة العضوية. العضوية المتاحة الآن وتفاصيل كورس المحادثة في صفحة العضوية.",
     "New accounts get a free period with full access; the Membership page says how long. The membership open now and the Speaking Course details are there too.",
     ["/membership"]),
    (("وصول", "كفيفة", "نظر", "قارئ", "تكبير", "تباين", "accessib", "blind", "screen reader", "contrast", "larger"),
     "وضع الوصول من زر الشخص أعلى كل صفحة أو من إعداداتك: خط أكبر، تباين عالٍ، بلا حركة، وأزرار «استمعي» بصوت أنثوي، والنسخة النصية للملفات مفتوحة دائمًا.",
     "Accessibility mode (person button at the top of every page, or in your settings): larger text, high contrast, no motion, read-aloud buttons with a female voice, and file text versions always open.",
     ["/auth/profile"]),
    (("شارة", "شارات", "لقب", "رتبة", "وقت", "ساعات", "badge", "title", "rank", "hours", "time"),
     "تجدين وقت تدريبك (هذا الأسبوع، هذا الشهر، المجموع) وهدفك الأسبوعي وشاراتك ولقبك في «قلعتي». كل شارة فيها شرح لطريقة الحصول عليها وشريط تقدّم.",
     "Your practice time (week, month, total), weekly goal, badges and title are in My Castle. Every badge shows how to earn it and a progress bar.",
     ["/my-castle/"]),
    (("حماس", "سلسلة", "شعلة", "استرايك", "ترتيب", "streak", "flame", "ranking"),
     "الشعلة أعلى الصفحة تعدّ أيام دخولكِ المتتالية، وفي صفحة «حماسي» ترين أيضًا أيام التزامكِ بمهام الكورس، ويمكنكِ استعادة يوم فاتكِ بنقاط القلعة. وترتيب النقاط للقلعة كلها ولكورسكِ في صفحة «ترتيب النقاط».",
     "The flame at the top counts your days in a row in the castle. “My streaks” also shows your days in a row of course tasks and lets you win back a missed day with castle points. The points ranking covers the whole castle and your course.",
     ["/my-castle/streak", "/my-castle/ranking"]),
    (("مدربة", "تحدي", "تحدّي", "coach", "challenge"),
     "مدرّبة المحادثة تعطيك تحدّيًا يوميًا: اكتبي أو تكلّمي بالإنجليزية وستردّ عليك بنصيحة واحدة لطيفة، ويكبر عدد أيامك المتتالية.",
     "The speaking coach gives you a daily challenge: write or speak in English and it answers with one gentle tip, and your daily streak grows.",
     ["/coach/"]),
]
