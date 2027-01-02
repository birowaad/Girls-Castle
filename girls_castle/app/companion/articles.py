"""What Dalila knows, one short answer per question members really ask. This is the only place her facts live.

Each article: id, question (ar, en), search keys, answer (ar, en), pages. She uses them in three ways:
  1. a member presses a ready question: the answer comes from here at once, without the AI;
  2. a member writes freely: the articles closest to her question are given to the AI, which may use nothing else;
  3. the AI is down or its free allowance is used up: the closest article is the answer.
So when a page or a rule changes, change the article. Numbers the team can change in the admin are {placeholders}, filled
by facts(). Answers the team wrote to members and marked «teach Dalila» (SupportQuestion.taught) are added at run time.

`keys` are words or short phrases separated by «،» or ",": a phrase counts when all its words are in the question.
Endings, «ال», hamzas and vowels are ignored (stem()), so one form of a word is enough. Tests: tests/test_companion_support.py.
"""
import math
import re
from collections import namedtuple

Article = namedtuple("Article", "id q_ar q_en keys a_ar a_en pages")


def _a(id, q_ar, q_en, keys, a_ar, a_en, *pages):
    return Article(id, q_ar, q_en, [k.strip() for k in re.split("[،,]", keys) if k.strip()], a_ar, a_en, pages)


ARTICLES = [
    # ------------------------------------------------------------ account
    _a("signup", "كيف أنشئ حسابًا؟", "How do I create an account?",
       "إنشاء حساب، انشئ حساب، حساب جديد، تسجيل جديد، أسجل، اسجل في المنصة، اشترك في الموقع، create account, sign up, register",
       "اضغطي «انضمّي إلى القلعة»، ثم سجّلي ببريدكِ أو بزر «المتابعة بحساب Google». كلمة المرور 10 أحرف على الأقل مع حرف كبير ورقم. القلعة للنساء فقط، من عمر 18 سنة فأكثر.",
       "Press “Join the castle”, then sign up with your email or “Continue with Google”. The password needs at least 10 characters with a capital letter and a number. The castle is for women aged 18 and over.",
       "/auth/register"),
    _a("guest_tour", "هل أستطيع رؤية القلعة قبل التسجيل؟", "Can I look around before signing up?",
       "ضيفة، كضيفة، جولة الضيفة، زائرة، أتفرج، الاطلاع على القلعة، بدون حساب، بلا حساب، بدون تسجيل، قبل التسجيل، guest, tour, visitor, look around, without an account",
       "نعم، تجوّلي في القلعة كضيفة بلا حساب: ترين نموذجًا لصفحة العضوة ومهام اليوم والجلسات، وتجرّبين تمرينًا قصيرًا، ويمكنكِ أخذ اختبار المستوى أيضًا. وعندما تعجبكِ القلعة، أنشئي حسابكِ المجاني.",
       "Yes, tour the castle as a guest, no account needed: see a sample member page, daily tasks and sessions, try a short exercise, and take the level test too. When you like it, create your free account.",
       "/guest", "/auth/register"),
    _a("password", "نسيت كلمة المرور، ماذا أفعل؟", "I forgot my password. What do I do?",
       "نسيت كلمة، كلمة المرور، كلمة السر، الباسورد، الرقم السري، ما قادرة أدخل حسابي، لا أستطيع الدخول، تسجيل الدخول، password, log in, sign in, login",
       "من صفحة تسجيل الدخول اضغطي «نسيتِ كلمة المرور؟» واكتبي بريدكِ. يصلكِ رابط لاختيار كلمة جديدة، وإن لم يصل بالبريد يرسله لكِ الفريق على تلغرام. وإن كنتِ سجّلتِ بحساب Google فادخلي بزر Google مباشرة.",
       "On the sign-in page press “Forgot your password?” and enter your email. You get a link to choose a new one; if it does not arrive by email, the team sends it on Telegram. If you signed up with Google, just use the Google button.",
       "/auth/login"),
    _a("profile", "كيف أعدّل ملفي الشخصي وصورتي؟", "How do I edit my profile and picture?",
       "ملفي، ملف شخصي، تعديل ملف، صورتي، أغير صورة، تغيير اسم، اسمي، نبذة، أفاتار، profile, picture, photo, avatar, change my name",
       "اضغطي صورتكِ أعلى الشاشة ثم «ملفي الشخصي»، ومن القلم أو صفحة الإعدادات غيّري الصورة والاسم والنبذة والاهتمامات. عندما تكمّلين كل البنود (الصورة، النبذة، الدولة، المدينة، المهنة، الأهداف، تلغرام، واختبار المستوى) تحصلين على شارة «ملف شخصي مميز».",
       "Tap your picture at the top, then “My profile”. The pencil or the settings page changes your picture, name, bio and interests. Completing every item earns the “distinguished profile” badge.",
       "/auth/profile"),
    _a("language", "كيف أغيّر اللغة أو الوضع الليلي؟", "How do I change the language or night mode?",
       "لغة الموقع، أغير اللغة، تغيير اللغة، الوضع الليلي، وضع ليلي، داكن، الوضع النهاري، language, night mode, dark mode",
       "زر اللغة وزر القمر (الوضع الليلي) في أعلى الصفحة، وعلى الجوال تجدينهما أيضًا داخل القائمة. اختياركِ يُحفظ للمرات القادمة.",
       "The language button and the moon (night mode) are at the top of the page, and inside the menu on phones. Your choice is remembered."),
    _a("a11y", "كيف أستخدم المنصة بقارئ شاشة أو بخط أكبر؟", "Can I use a screen reader or larger text?",
       "وضع الوصول، كفيفة، ضعف نظر، ضعيفة البصر، قارئ شاشة، تكبير الخط، خط أكبر، تباين، accessibility, blind, screen reader, contrast, larger text",
       "فعّلي «وضع الوصول» من زر الشخص أعلى كل صفحة أو من إعداداتكِ: خط أكبر، وتباين عالٍ، بلا حركة، وأزرار «استمعي» بصوت أنثوي، والنسخة النصية لملفات PDF مفتوحة دائمًا. والمنصة تعمل مع قارئات الشاشة.",
       "Turn on accessibility mode with the person button at the top of every page or in your settings: larger text, high contrast, no motion, read-aloud buttons with a female voice, and PDF text versions always open. Screen readers are supported.",
       "/auth/profile"),
    _a("install", "كيف أثبّت القلعة على جوالي؟", "How do I install the castle on my phone?",
       "تثبيت التطبيق، أثبت التطبيق، تحميل التطبيق، أنزل التطبيق، تطبيق، الشاشة الرئيسية، install, app, download the app, home screen",
       "أندرويد: افتحي الموقع في Chrome، ثم قائمة النقاط الثلاث، ثم «تثبيت التطبيق» أو «إضافة إلى الشاشة الرئيسية». آيفون: افتحيه في Safari، ثم زر المشاركة، ثم «إضافة إلى الشاشة الرئيسية». على الآيفون ادخلي الغرف الصوتية من Safari لا من التطبيق المثبّت.",
       "Android: open the site in Chrome, then the three-dot menu, then “Install app” or “Add to home screen”. iPhone: open it in Safari, then Share, then “Add to Home Screen”. On iPhone, enter voice rooms from Safari, not the installed app.",
       "/app"),
    # ------------------------------------------------------------ first steps, level
    _a("first_steps", "أنا جديدة، من أين أبدأ؟", "I'm new. Where do I start?",
       "جديدة، من وين أبدأ، من أين أبدأ، كيف أبدأ، بداية، أول مرة، أول خطوة، كيف تعمل المنصة، شرح المنصة، دليل، start, new here, begin, how does it work, guide",
       "أربع خطوات: 1. خذي اختبار المستوى (حوالي 5 دقائق). 2. اربطي تلغرام لتصلكِ التذكيرات. 3. ادخلي غرفة تدرّب أو احجزي فعالية. 4. جرّبي مدرّبة المحادثة 10 دقائق في اليوم. ودليل القلعة المصوّر يشرح كل شيء.",
       "Four steps: 1. Take the level test (about 5 minutes). 2. Link Telegram for reminders. 3. Enter a practice room or book an event. 4. Try the speaking coach for 10 minutes a day. The illustrated guide (in Arabic) explains everything.",
       "/guide", "/placement/"),
    _a("level_test", "كيف أختبر مستواي؟", "How do I test my level?",
       "اختبر مستواي، أختبر مستوى، اختبار المستوى، اختبار مستواي، تحديد المستوى، اعرف مستواي، مستواي، نتيجة الاختبار، placement, level test, my level, test my level",
       "اختبار المستوى بالميكروفون فقط، حوالي 5 دقائق: سؤال، وصورة تصفينها، وجمل تكررينها، ثم حديث قصير. اسمحي للمتصفح بالميكروفون عندما يسألكِ، ويظهر مستواكِ مع ملاحظات خلال دقيقة أو دقيقتين. لا نجاح فيه ولا رسوب.",
       "The level test uses only your microphone and takes about 5 minutes: a question, a picture to describe, sentences to repeat and a short talk. Allow the microphone when asked; your level and feedback appear in a minute or two. Nobody passes or fails.",
       "/placement/"),
    _a("retake", "متى أعيد اختبار المستوى؟", "When can I retake the level test?",
       "إعادة اختبار، أعيد الاختبار، أعيد اختبار المستوى، اختبار مرة ثانية، اختبار مرة أخرى، retake, test again",
       "الإعادة المجانية بعد 30 يومًا من آخر اختبار. وإن لم ترغبي بالانتظار يمكنكِ إعادته الآن مقابل {retake} نقطة من نقاط القلعة، ولا ينقص لقبكِ.",
       "You can retake it free 30 days after your last test. If you prefer not to wait, retake it now for {retake} castle points; your title does not go down.",
       "/placement/"),
    _a("plan", "ما هي «خطتي»؟", "What is “My plan”?",
       "خطتي، خطة، خطة الأسابيع، خطة دراسة، أدرس بنفسي، تعلم ذاتي، my plan, study plan",
       "«خطتي» خطة دراسة لأربعة أسابيع على مستواكِ وعلى أضعف مهارة عندكِ في الاختبار، تتبعينها وحدكِ وكل مصادرها مجانية. تتغيّر عندما تعيدين الاختبار.",
       "“My plan” is a four-week study plan for your level and your weakest skill in the test. You follow it by yourself and all its sources are free. It changes when you retake the test.",
       "/my-castle/plan"),
    # ------------------------------------------------------------ membership
    _a("free_month", "كيف يتجدد شهري المجاني؟", "How does my free month renew?",
       "الشهر المجاني، شهر مجاني، شهري، يتجدد، تجديد، ينتهي اشتراكي، انتهت عضويتي، مجاني، فترة مجانية، تجربة مجانية، free month, renew, free, trial",
       "{month_ar}",
       "{month_en}",
       "/my-castle/", "/membership"),
    _a("membership", "ما العضويات المتاحة؟ وكم السعر؟", "Which memberships are there, and what do they cost?",
       "اشتراك، عضوية، عضويات، سعر، أسعار، كم سعر، بكم، رسوم، تكلفة، الاشتراك المدفوع، باقة، membership, price, cost, plan, subscribe",
       "كل ما هو متاح الآن، من العضوية المجانية إلى كورس المحادثة وأسعاره الحالية، مكتوب في صفحة العضوية. لأي سؤال عن الاشتراك راسلي الأستاذة ابتهال من الزر في الصفحة نفسها.",
       "Everything open now, from the free membership to the Speaking Course and its current prices, is on the Membership page. For questions about subscribing, use the button there to message Ms. Ibtihal.",
       "/membership"),
    _a("pay", "كيف أدفع وأؤكد مقعدي؟", "How do I pay and confirm my seat?",
       "كيف أدفع، دفع، الدفع، حوّلت، تحويل، إيصال، تأكيد الدفع، بانتظار تأكيد الدفع، بنكك، pay, payment, receipt, transfer",
       "الدفع يتم بالاتفاق مع الأستاذة ابتهال على تلغرام، والزر في صفحة العضوية وصفحة الكورس. بعد أن يؤكد الفريق الدفع يُفتح الكورس في «كورساتي». لا تكتبي بيانات بطاقتكِ أو حسابكِ البنكي هنا.",
       "Payment is arranged with Ms. Ibtihal on Telegram; the button is on the Membership page and on the course page. Once the team confirms it, the course opens in “My courses”. Never write card or bank details here.",
       "/membership", "/courses/mine"),
    _a("founding", "ما هو عرض العضوية المؤسِّسة؟", "What is the founding-member offer?",
       "مؤسسة، العضوية المؤسسة، رابط المؤسسة، رابط العضوية، رابط الدعوة، رابطي الخاص، دعوة صديقاتي للمنصة، خصم دائم، founding, founder, founding-member link, share link",
       "{founding_ar}",
       "{founding_en}",
       "/my-castle/founding"),
    # ------------------------------------------------------------ speaking: events and rooms
    _a("join_event", "كيف أحجز فعالية وأحضرها؟", "How do I join a session or an event?",
       "أنضم جلسة، أنضم إلى جلسة، أحضر جلسة، أحضر فعالية، أحجز فعالية، حجز، فعالية، فعاليات، سأحضر، نادي الخميس، موعد الفعالية، join session, join event, book, event, rsvp, thursday club",
       "1. افتحي «الفعاليات» واختاري موعدًا يناسبكِ (الأوقات بتوقيتكِ). 2. اضغطي «سأحضر». 3. تُفتح الغرفة قبل البداية بـ15 دقيقة: ادخليها واضغطي «انضمّي بالمايكروفون». إن تغيّرت ظروفكِ فألغي حجزكِ ليأخذ مقعدكِ غيركِ.",
       "1. Open Events and pick a time that suits you (shown in your time zone). 2. Press “I'll join” (RSVP). 3. The room opens 15 minutes before the start: enter and press “Join with microphone”. If your plans change, cancel so someone else can take the seat.",
       "/events/", "/practice/"),
    _a("cannot_book", "لماذا لا أستطيع حجز هذه الفعالية؟", "Why can't I book this event?",
       "لا أستطيع الحجز، ما قادرة أحجز، ما بقدر أحجز، فعالية مقفلة، فعالية خاصة، خاصة بطالبات، فعالية مكتملة، لا أستطيع حجز، can't book, cannot book, event locked, event full",
       "الأسباب المعتادة: الفعالية مكتملة، أو خاصة بطالبات الكورسات المدفوعة، أو لدفعة معيّنة. وطالبة الكورس المدفوع تحجز فعاليات مدرّبتها وفعاليات العضوات فقط. اختاري فعالية أخرى، أو أرسلي سؤالكِ للفريق مع اسم الفعالية.",
       "Usual reasons: the event is full, it is only for paid-course students, or it belongs to one batch. A paid-course student books only her own trainer's events and those of other members. Choose another event, or send the team your question with the event's name.",
       "/events/"),
    _a("host_event", "كيف أفتح فعالية بنفسي؟", "How do I host my own event?",
       "أفتح فعالية، أعمل فعالية، أنشئ فعالية، أجدول موضوع، أستضيف، فعاليتي، أعلن عن فعالية، host event, create event, schedule event, my own event",
       "من صفحة «الفعاليات» اضغطي «افتحي وجدولي موضوعًا»، واكتبي الموضوع والتاريخ والوقت، وتُنشأ غرفتها وحدها. ويمكن لطالبات الكورسات المدفوعة والعضوات المشتركات الإعلان عنها في مجتمع القلعة.",
       "On the Events page press “Open and schedule a topic”, then write the topic, date and time; its room is created for you. Paid-course students and subscribed members can also announce it in the castle community.",
       "/events/", "/community/"),
    _a("invite", "كيف أدعو رفيقاتي إلى فعالية؟", "How do I invite companions to an event?",
       "أدعو، أدعو صديقتي، أدعو رفيقتي، دعوة إلى فعالية، دعوة صديقة، أعزم، invite, invite friend",
       "احجزي الفعالية أولًا بزر «سأحضر»، ثم انزلي في صفحتها إلى «ادعي رفيقاتكِ» واختاري من صديقاتكِ أو رفيقة أسبوعكِ. تصلها الدعوة في القلعة وعلى تلغرام وترد بضغطة واحدة. الدعوة لا تحجز لها مقعدًا حتى توافق.",
       "Book the event first with “I'll join”, then on its page find “Invite your companions” and pick friends or this week's partner. She gets it in the castle and on Telegram and answers with one tap. An invitation does not hold a seat until she says yes.",
       "/events/", "/my-castle/members"),
    _a("practice_room", "كيف أدخل غرف التدرّب أو أفتح غرفة؟", "How do I use the practice rooms?",
       "غرفة، غرف، غرفة تدرب، غرفة تدريب، غرف التدرب، أفتح غرفة، أدخل غرفة، أتكلم مع عضوات، ممارسة المحادثة، practice room, open a room, enter a room, talk with members",
       "افتحي «غرف التدرّب». إن وجدتِ غرفة مفتوحة فاضغطي «انضمي إلى الغرفة»، وإلا فافتحي غرفتكِ: اكتبي الموضوع واختاري المستوى والمقاعد والمدة. داخل الغرفة اضغطي «انضمّي بالمايكروفون». الكاميرا اختيارية ومغلقة عند الدخول.",
       "Open Practice rooms. If a room is open press “Join the room”; if not, open yours: write a topic and choose level, seats and length. Inside, press “Join with microphone”. The camera is optional and off when you enter.",
       "/practice/"),
    _a("wheel", "ما هي عجلة الأسئلة؟", "What is the question wheel?",
       "عجلة، عجلة الأسئلة، عجلة الاسئلة، ماذا أقول في الغرفة، موضوع الأسبوع، أسئلة للنقاش، question wheel, wheel, what to talk about",
       "عجلة الأسئلة أداة داخل الفعاليات وغرف التدرّب: تختار لكنّ سؤالًا سهلًا أو متوسطًا أو صعبًا عن موضوع الفترة، ومن دورها الإجابة. مفيدة إن لم تعرفي عمّ تتحدثين، ويتغيّر موضوعها مرتين في الأسبوع.",
       "The question wheel is a tool inside events and practice rooms: it picks an easy, medium or hard question on the current topic and whose turn it is. Handy when you don't know what to talk about; the topic changes twice a week.",
       "/practice/", "/events/"),
    _a("mic", "الميكروفون لا يعمل أو لا يسمعني أحد", "My microphone doesn't work or nobody hears me",
       "ميكروفون، مايكروفون، المايك، مايك ما شغال، الميكروفون لا يعمل، لا أحد يسمعني، ما بسمعوني، صوتي ما واصل، صوتي لا يصل، سماح ميكروفون، مايك محظور، microphone, mic, nobody hears me, can't hear me, not working",
       "1. افتحي الموقع في Chrome أو Safari نفسه، لا من داخل تلغرام أو فيسبوك. 2. في صفحة الغرفة اضغطي «جرّبي الميكروفون» واختاري «السماح». 3. إن كان محظورًا، فمن الأيقونة بجانب عنوان الموقع اسمحي بالميكروفون ثم حدّثي الصفحة. 4. أغلقي أي مكالمة هاتف أو واتساب مفتوحة.",
       "1. Open the site in Chrome or Safari itself, not inside Telegram or Facebook. 2. On the room page press “Try the microphone” and choose “Allow”. 3. If it is blocked, press the icon beside the site address, allow the microphone and reload. 4. Close any phone or WhatsApp call.",
       "/practice/"),
    _a("connection", "الصوت يتقطع أو المكالمة لا تتصل", "The sound cuts out or the call won't connect",
       "جاري الاتصال، الصوت يتقطع، الصوت بيتقطع، بقطع، صوت متقطع، يقطع، النت يقطع، انقطع الصوت، النت ضعيف، شبكة ضعيفة، الاتصال ضعيف، ما بتتصل، لا أسمع، ما بسمع، connecting, cuts out, weak connection, can't hear, slow internet",
       "ابقي في المكالمة إن انقطع الصوت، فالاتصال يعود وحده غالبًا. ولتحسينه: اكتمي الميكروفون وأنتِ تستمعين، وأغلقي الكاميرا، واستخدمي سماعة. إن طال «جارٍ الاتصال…» فاخرجي من المكالمة وانضمّي من جديد، أو جرّبي شبكة أخرى. والعودة خلال 10 دقائق لا تضيّع وقتكِ.",
       "Stay in the call when the sound drops: it usually comes back by itself. To help: mute while listening, turn the camera off, use a headset. If “Connecting…” lasts long, leave the call and join again, or try another network. Coming back within 10 minutes keeps your time.",
       "/practice/"),
    _a("iphone", "كيف أدخل الجلسات من الآيفون؟", "How do I join sessions on an iPhone?",
       "آيفون، ايفون، سفاري، قفل الشاشة، أخرج من التطبيق، iphone, safari, lock screen",
       "على الآيفون ادخلي الجلسات من متصفح Safari، لا من التطبيق المثبّت؛ لأن التطبيق قد يوقف الميكروفون عندما تُقفل الشاشة أو تفتحين تطبيقًا آخر. لا تغلقي صفحة الغرفة أثناء الجلسة.",
       "On iPhone, join sessions from Safari, not the installed app: the app can stop the microphone when the screen locks or you open another app. Keep the room page open during the session.",
       "/practice/"),
    _a("camera_screen", "هل الكاميرا إلزامية؟ وكيف أشارك شاشتي؟", "Is the camera required? How do I share my screen?",
       "كاميرا، الكاميرا، فيديو، يشوفوني، مشاركة الشاشة، أشارك شاشتي، camera, video, share screen, share my screen",
       "لا، الكاميرا اختيارية دائمًا ومغلقة عند الدخول، والحديث بالصوت يكفي. ويمكنكِ مشاركة شاشتكِ من اللابتوب أو الكمبيوتر من أزرار الغرفة، والمضيفة تستطيع عرض درس تشاهدنه معًا.",
       "No. The camera is always optional and off when you enter; voice is enough. You can share your screen from a laptop or computer with the room's buttons, and the host can show a lesson you all watch together."),
    _a("recording_privacy", "هل تُسجَّل المكالمات؟", "Are calls recorded?",
       "تسجيل المكالمة، تتسجل، بتتسجل، بيتسجل، تسجل صوتي، يسجلون، خصوصية، خصوصيتي، من يرى بياناتي، are calls recorded, recorded, privacy, private",
       "المنصة لا تسجّل المكالمات. وإن أرادت المضيفة التسجيل، يصلكِ طلب موافقة أولًا، ومن لا توافق لا يدخل صوتها في التسجيل. ووقت تدريبكِ بالتفصيل ومستواكِ لا يراهما إلا أنتِ والفريق.",
       "The platform does not record calls. If a host wants to record, you are asked first, and a member who does not agree is left out of the recording. Your detailed practice time and level are seen only by you and the team.",
       "/guidelines"),
    _a("time_counted", "كيف يُحسب وقت تدريبي؟", "How is my practice time counted?",
       "وقتي، وقت تدريبي، ساعاتي، دقائقي، وقتي ما اتحسب، لم يحسب وقتي، يحسب الوقت، هدفي الأسبوعي، هدف أسبوعي، practice time, my hours, minutes, time not counted, weekly goal",
       "يبدأ الحساب وحده عندما تضغطين «انضمّي بالمايكروفون» وتكون معكِ عضوة أخرى على الأقل، ويشمل وقت الاستماع. لا يُحسب إن كنتِ وحدكِ في الغرفة، ويتوقف بعد نصف ساعة متواصلة والميكروفون مغلق. وقت مدرّبة المحادثة لا يدخل فيه. تجدين وقتكِ هذا الأسبوع (من السبت) وهذا الشهر والمجموع في «قلعتي».",
       "Counting starts by itself when you press “Join with microphone” and at least one other member is there; listening counts too. It does not count while you are alone, and stops after half an hour with the microphone off. Time with the speaking coach is separate. Your time this week (from Saturday), this month and in total is in My Castle.",
       "/my-castle/"),
    # ------------------------------------------------------------ coach, book club, community
    _a("coach", "كيف أستخدم مدرّبة المحادثة؟", "How do I use the speaking coach?",
       "مدربة المحادثة، المدربة الآلية، المدربة الذكية، تحدي اليوم، تحدي المحادثة، أتدرب وحدي، coach, speaking coach, daily challenge, practise alone",
       "افتحي «مدرّبة المحادثة»، واضغطي «تحدّثي» مرة واحدة وتكلّمي براحتكِ حتى لو توقفتِ للتفكير، ثم «إيقاف»، وراجعي النص وأرسليه. يمكنكِ الكتابة أيضًا. هدف اليوم {coach} دقائق من المحادثة، ولا أحد يحكم عليكِ.",
       "Open the speaking coach, press “Speak” once and talk at your own pace, then “Stop”, check the text and send it. You can type too. The daily goal is {coach} minutes of conversation, and nobody judges you.",
       "/coach/"),
    _a("bookclub", "كيف أشارك في نادي الكتاب؟", "How do I join the Book Club?",
       "نادي الكتاب، كتاب، كتاب الأسبوع، قراءة، قصة، قصص، تصويت كتاب، book, book club, reading, story, stories",
       "افتحي «نادي الكتاب»: صوّتي لكتاب الأسبوع، واضغطي «سأقرأ مع النادي»، واقرئي جزء الأسبوع داخل المنصة، ثم ناقشيه مع العضوات في غرفة صوتية. وفيه أيضًا قراءات قصيرة من A1 إلى B2 مع القراءة الصوتية والمفردات.",
       "Open the Book Club: vote for the week's book, press “I'll read with the club”, read this week's part on the platform, then discuss it in a voice room. There are also short reads from A1 to B2 with read-aloud and vocabulary.",
       "/book-club/"),
    _a("community", "أين أكتب للعضوات وأتحدث معهن؟", "Where can I write to other members?",
       "مجتمع القلعة، المجتمع، أكتب منشور، منشور، أنشر، تعليق، استطلاع، community, post, comment, poll",
       "في «مجتمع القلعة»: مساحة واحدة لكل العضوات تكتبين فيها وتردّين وترسلين صورة أو ملاحظة صوتية أو استطلاعًا. طالبات الكورسات لهن أيضًا قروب خاص داخل صفحة الكورس.",
       "In the castle community: one place for all members to write, reply and send a picture, a voice note or a poll. Course students also have a private group on their course page.",
       "/community/"),
    _a("friends", "كيف أضيف صديقات وأتواصل معهن؟", "How do I add friends?",
       "أضيف صديقة، إضافة صديقة، صديقات، طلب صداقة، أتعرف على عضوات، شريكة محادثة، العضوات، add friend, friends, find members, speaking partner",
       "في صفحة «العضوات» ابحثي بالاسم أو المستوى أو الاهتمام، ثم اضغطي «إضافة صديقة». عندما تقبل يظهر لكما حساب تلغرام، ويمكنكما دعوة بعضكما إلى الفعاليات وبدء تحدي الحماس.",
       "On the Members page search by name, level or interest, then press “Add friend”. Once she accepts you can see each other's Telegram, invite each other to events and start a streak together.",
       "/my-castle/members"),
    _a("behaviour", "كيف أبلغ عن إساءة أو إزعاج؟", "How do I report bad behaviour?",
       "إبلاغ، أبلغ عن، إساءة، إزعاج، تحرش، سخرية، ضايقتني، ضايقني، مضايقة، شكوى، رجل في الغرفة، report, abuse, harassment, complaint",
       "سلامتكِ أولًا: غادري الغرفة أو المحادثة، ولستِ مضطرة لتبرير ذلك. بلّغي عن المنشور من زر الإبلاغ، أو أرسلي ما حدث للفريق من الزر أدناه، وستطّلع عليه المشرفة. السخرية والإساءة ممنوعتان في القلعة.",
       "Your safety comes first: leave the room or chat, you owe nobody an explanation. Report a post with its report button, or send the team what happened with the button below and a moderator will read it. Mockery and abuse are not allowed here.",
       "/guidelines"),
    # ------------------------------------------------------------ points, streaks, honour
    _a("points", "كيف أكسب النقاط؟ وفيمَ أستخدمها؟", "How do I earn points and what are they for?",
       "نقاط، نقطة، نقاطي، أكسب نقاط، رصيد النقاط، نقاط القلعة، points, earn points",
       "تكسبين 5 نقاط لكل فعالية أو جلسة، ونقطة لكل 10 دقائق كلام في الغرف، ونقطتين لكل منشور، ونقطة لكل تعليق، و{lesson} لكل درس و{task} لكل مهمة كورس. تستخدمينها لاستعادة يوم من حماسكِ ({restore}) أو لإعادة اختبار المستوى مبكرًا ({retake}). والصرف لا ينقص لقبكِ.",
       "You earn 5 points per event or session, 1 per 10 minutes of talking in rooms, 2 per post, 1 per comment, {lesson} per lesson and {task} per course task. Spend them to win back a streak day ({restore}) or retake the level test early ({retake}). Spending never lowers your title.",
       "/my-castle/ranking"),
    _a("titles", "ما هي الألقاب والشارات؟", "What are titles and badges?",
       "لقب، ألقاب، لقبي، رتبة، شارة، شارات، شاراتي، وسام، أوسمة، ملكة القلعة، title, rank, badge, badges",
       "لقبكِ يكبر مع نقاطكِ وأيامكِ في القلعة ولا ينزل أبدًا: قادمة جديدة، ساكنة القلعة، صوت القلعة، فارسة الكلمة، أميرة القلعة، ملكة القلعة. والشارات لإنجازات محددة مثل أول فعالية وأول ساعة كلام. اضغطي أي شارة في ملفكِ لتري طريقة الحصول عليها.",
       "Your title grows with your points and days in the castle and never goes down: Newcomer, Castle Resident, Voice of the Castle, Knight of the Word, Castle Princess, Castle Queen. Badges mark achievements such as your first event or first hour of talking. Tap a badge in your profile to see how to earn it.",
       "/my-castle/"),
    _a("streak", "ما هي الحماسة (الشعلة)؟ وكيف أستعيدها؟", "What is the streak flame and how do I win it back?",
       "حماسة، حماسي، الحماس، شعلة، الشعلة، ستريك، سلسلة، أيام متتالية، انقطعت سلسلتي، فاتني يوم، أستعيد، streak, flame, days in a row, win back",
       "الشعلة أعلى الصفحة تعدّ أيام دخولكِ المتتالية. إن فاتكِ يوم أو يومان بعد سلسلة من 3 أيام أو أكثر، استعيديهما من صفحة «حماسي» خلال 3 أيام مقابل {restore} نقاط لليوم، بحد أقصى 4 أيام في الشهر. وتقدرين تبدئي تحدي حماس مع صديقة.",
       "The flame at the top counts your days in a row in the castle. If you miss one or two days after a streak of 3 or more, win them back on “My streaks” within 3 days for {restore} points a day, up to 4 days a month. You can also keep a streak with a friend.",
       "/my-castle/streak"),
    _a("honor", "ما هي لوحة الشرف وترتيب النقاط؟ وكيف أخفي اسمي؟", "What are the wall of honour and the ranking? Can I hide my name?",
       "لوحة الشرف، ترتيب، ترتيب النقاط، ترتيب ساعات التدريب، الأكثر تدريبًا، الأكثر تحدثًا، المتصدرات، أخفي اسمي، إخفاء اسمي، wall of honour, honor, ranking, leaderboard, hide my name",
       "لوحة الشرف تحتفي بإنجازات العضوات، و«ترتيب ساعات التدريب والنقاط» يعرض أوائل القلعة كلها هذا الأسبوع وهذا الشهر والشهر الماضي ومنذ البداية. إن أردتِ الخصوصية، فزر إخفاء اسمكِ في صفحة الترتيب نفسها. وطالبة الكورس المدفوع تظهر «عضوة من القلعة» بلا اسم، إلا إذا وافقت في لوحة الشرف.",
       "The wall of honour celebrates members' achievements, and the practice hours and points ranking shows the top members of the whole castle this week, this month, last month and of all time. For privacy, hide your name on the ranking page itself. A paid-course student shows as “A castle member”, without her name, unless she agrees on the wall of honour.",
       "/my-castle/honor", "/my-castle/ranking"),
    # ------------------------------------------------------------ Telegram
    _a("telegram", "كيف أربط تلغرام لتصلني التذكيرات؟", "How do I link Telegram for reminders?",
       "ربط تلغرام، أربط تلغرام، تلغرام، تليجرام، تيليجرام، بوت، تذكير، تذكيرات، ما بتصلني تذكيرات، لا تصلني التذكيرات، إشعارات، telegram, reminder, reminders, bot, notifications",
       "1. افتحي «قلعتي» وانزلي إلى «التذكيرات». 2. اضغطي «اربطي تلغرام» فيُفتح بوت القلعة. 3. اضغطي «ابدأ» (Start). كتابة معرّف تلغرام في ملفكِ وحدها لا تكفي. بعدها يصلكِ تذكير قبل كل فعالية حجزتِها بيوم وبساعة وبنصف ساعة.",
       "1. Open My Castle and go down to Reminders. 2. Press “Link Telegram”; the castle bot opens. 3. Press Start. Writing your Telegram name in your profile is not enough. You then get a reminder a day, an hour and half an hour before each event you booked.",
       "/my-castle/"),
    _a("telegram_stop", "كيف أوقف رسائل البوت؟", "How do I stop the bot's messages?",
       "أوقف التذكيرات، إيقاف التذكيرات، أوقف الرسائل، أوقف رسائل البوت، رسائل كثيرة، فك الربط، stop messages, stop reminders, unlink, too many messages",
       "من «قلعتي» ثم «التذكيرات» توقفين الكل أو تذكيرات المهام أو الحماس فقط. أو أرسلي للبوت: /tasks_off لإيقاف المهام، و/streak_off للحماس، و/stop لإيقاف كل شيء.",
       "In My Castle, under Reminders, pause everything or only task or streak messages. Or send the bot /tasks_off for tasks, /streak_off for streaks, /stop for everything.",
       "/my-castle/"),
    # ------------------------------------------------------------ courses
    _a("courses", "أين أجد الدورات؟ وكيف أسجّل؟", "Where are the courses and how do I enrol?",
       "دورة، دورات، الدورات، كورس، كورسات، كورس المحادثة، أسجل في كورس، التسجيل في الكورس، الكورسات المتاحة، course, courses, enrol, enroll, speaking course",
       "الدورات المتاحة ومواعيدها في صفحة «الدورات». في كورس المحادثة المدفوع مهام قصيرة كل يوم، ومكالمة مع رفيقة، وجلسات مباشرة مع المدرّبة، وشهادة في النهاية. اختاري الدفعة وسجّلي، ثم أكّدي الدفع مع الأستاذة ابتهال.",
       "Open courses and their dates are on the Courses page. The paid Speaking Course has short daily tasks, a call with a partner, live sessions with the trainer and a certificate at the end. Choose a batch and enrol, then confirm payment with Ms. Ibtihal.",
       "/programs/", "/membership"),
    _a("my_course", "أين أجد كورسي ومهام اليوم؟", "Where are my course and today's tasks?",
       "كورسي، كورساتي، مهام اليوم، مهمة اليوم، مهامي، دروسي، الكورس ما ظاهر، الكورس لا يظهر، كورسي ما فتح، my course, my courses, today's tasks, tasks",
       "بطاقة الكورس في أعلى «قلعتي» وفيها مهام اليوم، وكل كورساتكِ في «كورساتي». إن كان مكتوبًا «بانتظار تأكيد الدفع» فسيُفتح بعد تأكيد الفريق. وإن دفعتِ ولم يظهر، فأرسلي سؤالكِ للفريق من الزر أدناه.",
       "Your course card with today's tasks is at the top of My Castle, and all your courses are in “My courses”. “Waiting for payment confirmation” means it opens once the team confirms. If you paid and it still does not show, send the team your question below.",
       "/courses/mine", "/my-castle/"),
    _a("deadline", "متى آخر موعد لتسليم المهام؟", "When are course tasks due?",
       "موعد التسليم، تسليم المهام، آخر موعد، فات موعد المهمة، مهمة متأخرة، أرسل متأخرة، due, deadline, late task, submit late",
       "كل مهمة يومية تُسلَّم حتى الساعة 8 صباحًا من اليوم التالي بتوقيت السودان، وملخص الأسبوع حتى الخميس 8 صباحًا. بعد الموعد يمكنكِ الإرسال متأخرة لمدة 7 أيام بنقاط أقل. والموعد مكتوب على كل مهمة.",
       "Each daily task is due by 8 AM the next day, Sudan time, and the weekly summary by Thursday 8 AM. You can still send it late for 7 days, for fewer points. The due time is written on every task.",
       "/courses/mine"),
    _a("task_not_counted", "أنجزت المهمة ولم تُحسب، لماذا؟", "I finished a task but it wasn't counted. Why?",
       "المهمة لم تحسب، المهمة ما اتحسبت، ما اتحسبت، لم تحتسب، أنجزت المهمة، خلصت المهمة، task not counted, not counted",
       "راجعي هذه الأسباب: التسجيل أقصر من المدة المطلوبة، أو لم تضغطي «إرسال التسجيل»، أو أُرسل العمل على تلغرام بدل المنصة، أو كانت المكالمة في غرفة أخرى غير غرفة رفيقتكِ (اضغطي «تم» في المهمة). إن بقيت المشكلة فأرسليها للفريق مع اسم المهمة واليوم.",
       "Check these: the recording is shorter than required, “Send recording” was not pressed, the work was sent on Telegram instead of here, or the call was in a room other than your pair's (press “Done” on the task). If it is still missing, send the team the task's name and day.",
       "/my-castle/done", "/courses/mine"),
    _a("rerecord", "كيف أحذف تسجيلي وأرسل غيره؟", "How do I delete my recording and send a new one?",
       "أحذف التسجيل، حذف تسجيل، أعيد التسجيل، أسجل من جديد، تسجيل جديد، delete recording, record again, new recording",
       "افتحي المهمة نفسها واضغطي حذف التسجيل، ثم سجّلي من جديد وأرسلي. يمكن ذلك ما دامت المدرّبة لم تضع الدرجة بعد. وإلى أن ترسلي الجديد تُعدّ المهمة غير منجزة.",
       "Open the same task, delete the recording, then record and send again. You can do this until the trainer has marked it. Until the new one is sent, the task counts as not done.",
       "/courses/mine"),
    _a("partner", "كيف أكلّم رفيقتي في الكورس؟", "How does the partner call work?",
       "رفيقتي، رفيقة، مكالمة الرفيقة، رفيقة الأسبوع، شريكتي، مكالمة ثنائية، partner, partner call, my partner",
       "رفيقتكِ ثابتة طوال الأسبوع. افتحي مهمة المكالمة في كورسكِ واضغطي «ادخلي غرفة المكالمة»؛ الغرفة خاصة بكما، وتُحسب المهمة وحدها بعد إكمال الدقائق المطلوبة. اتفقا على الموعد مسبقًا على تلغرام أو في قروب الكورس.",
       "Your partner stays the same all week. Open the call task in your course and press “Enter the call room”; it is private to you two, and the task is counted by itself after the required minutes. Agree on a time first on Telegram or in the course group.",
       "/courses/mine"),
    _a("partner_absent", "رفيقتي لم تحضر، ماذا أفعل؟", "My partner didn't come. What do I do?",
       "رفيقتي غائبة، رفيقتي ما جات، رفيقتي لم تحضر، رفيقتي لا ترد، رفيقتي ما بترد، غياب الرفيقة، partner absent, partner didn't come, partner not answering",
       "ادخلي غرفة المكالمة أولًا، فيصلها إشعار أنكِ تنتظرينها. إن لم تأتِ خلال 5 دقائق اضغطي «رفيقتي غائبة، ضمّيني إلى زوج آخر»، وتُحسب دقائقكِ معهن تلقائيًا.",
       "Enter the call room first; she is told you are waiting. If she does not come within 5 minutes press “My partner is absent, add me to another pair”, and your minutes there count automatically.",
       "/courses/mine"),
    _a("clinic", "عندي مشكلة في القواعد أو النطق، من يساعدني؟", "Who can help me with grammar or pronunciation?",
       "عيادة، العيادة، مشكلة في النطق، مشكلة في القواعد، ما فاهمة القاعدة، نطق، قواعد، grammar, pronunciation, clinic",
       "طالبة الكورس المدفوع تكتب مشكلتها في «عيادة القواعد والنطق»، وتشتغل عليها المدرّبة في جلسة قصيرة أو ترد كتابة. ولغيرها: في «خطتي» روابط قواعد مستواكِ وفيديوهات الأصوات، ثم جرّبي ما تعلّمتِه مع مدرّبة المحادثة.",
       "Paid-course students write the problem in the Grammar & Pronunciation Clinic, and the trainer works on it in a short session or answers in writing. Everyone else: “My plan” has grammar links for your level and videos of the sounds; then try it with the speaking coach.",
       "/my-castle/clinic", "/my-castle/plan"),
    _a("certificate", "متى أحصل على شهادتي؟", "When do I get my certificate?",
       "شهادة، شهادتي، الشهادة، certificate",
       "تُفتح شهادتكِ في نهاية الكورس بعد إكمال كل الدروس والمهام. حينها تكتبين الاسم الذي تريدينه عليها وتحصلين عليها من صفحة الكورس، ولها رابط يتحقق منه أي شخص. وإن انتهى الكورس وفاتتكِ مهمة فراسلي الفريق.",
       "Your certificate opens at the end of the course once every lesson and task is done. You then type the name you want on it and get it on the course page, with a link anyone can verify. If the course ended and you missed a task, message the team.",
       "/courses/mine"),
    _a("course_survey", "أين استبيان نهاية الكورس، ومن يقرأ إجاباتي؟", "Where is the end-of-course survey, and who reads my answers?",
       "استبيان، الاستبيان، استبيان نهاية الكورس، تقييم الكورس، أقيّم الكورس، survey, course feedback, rate the course",
       "يظهر الاستبيان في «قلعتي» بعد انتهاء دفعتكِ وإكمالكِ الكورس، ويأخذ 5 إلى 7 دقائق. تقرأ إجاباتكِ مدرّبة دفعتكِ والإدارة فقط، وهي مرتبطة بحسابكِ، ولا تُنشر أبدًا. وقد يظهر قبل ذلك، داخل بطاقة كورسكِ في «قلعتي»، استبيان قصير عن المنصة فقط. وإن انتهت دفعتكِ ولم يظهر لكِ فراسلي الفريق.",
       "The survey appears in My Castle when your batch is over and you finished the course. It takes 5 to 7 minutes. Only your batch's trainer and the admins read your answers; they are linked to your account and are never published. A short survey only about the platform may appear earlier, inside your course card in My Castle. If your batch ended and you don't see it, message the team.",
       "/my-castle/"),
    _a("course_testimonial", "كيف أنشر رأيي في الكورس أو أسحبه؟", "How do I publish my opinion of the course, or withdraw it?",
       "أنشر رأيي، نشر رأيي، رأيي في الكورس، أسحب رأيي، سحب موافقة النشر، شاركي تجربتك، أشارك تجربتي، testimonial, course review, withdraw consent",
       "بعد إرسال الاستبيان يمكنكِ، إن أحببتِ، كتابة رأي منفصل للنشر من «شاركي تجربتك». تختارين الاسم الظاهر وأماكن النشر، ولا يظهر شيء قبل موافقتكِ واعتماد الإدارة. ومن الصفحة نفسها تسحبين الموافقة متى شئتِ فيختفي فورًا.",
       "After sending the survey you can, if you like, write a separate opinion for publishing in “Share your experience”. You choose the name shown and where it appears; nothing is public before you agree and an admin approves. You can withdraw on the same page at any time and it disappears at once.",
       "/my-castle/"),
    # ------------------------------------------------------------ help
    _a("suggest", "عندي اقتراح لتطوير المنصة", "I have a suggestion for the platform",
       "اقتراح، أقترح، فكرة، تطوير المنصة، ملاحظة على المنصة، suggestion, suggest, idea, feature",
       "يسعدنا ذلك! اكتبيه في صفحة الاقتراحات، ويقرؤه الفريق ويصلكِ إشعار بالقرار.",
       "We'd love it! Write it on the suggestions page; the team reads it and you are told the decision.",
       "/my-castle/suggest"),
    _a("contact", "كيف أتواصل مع الفريق أو المعلمة؟", "How do I contact the team or the teacher?",
       "أتواصل، تواصل، أكلم المعلمة، أكلم إنسانة، رقم، ابتهال، المعلمة، الأستاذة، الفريق، الإدارة، الدعم، خدمة العضوات، مساعدة، contact, teacher, team, support, human, help",
       "اكتبي سؤالكِ هنا ثم اضغطي «أرسلي سؤالي للفريق»، ويصلكِ الرد في القلعة وعلى تلغرام إن كان مربوطًا. وللاشتراك والدفع راسلي الأستاذة ابتهال مباشرة من صفحة العضوية.",
       "Write your question here and press “Send my question to the team”; the answer reaches you in the castle, and on Telegram if it is linked. For subscribing and payment, message Ms. Ibtihal from the Membership page.",
       "/membership"),
]
BY_ID = {a.id: a for a in ARTICLES}


def facts():
    """The numbers in the answers, from the live settings, so an answer never contradicts the site."""
    from flask import current_app
    from .. import free_month
    from ..founding import is_open
    from ..i18n import format_period
    from ..points import setting
    c = current_app.config
    rule = free_month.settings()
    ar, en = free_month.rule_words(rule, "ar"), free_month.rule_words(rule, "en")
    if rule["renew"]:
        renew_ar = (f"ليتجدد شهركِ المجاني احضري {ar['events']} وادخلي {ar['rooms']} للتدرّب خلال الشهر، في الأيام التي تناسبكِ. "
                    "تُحسب المشاركة بعد 5 دقائق في الصوت مع عضوة أخرى على الأقل، والغرفة نفسها تُحسب مرة واحدة. عدّادكِ في «قلعتي».")
        renew_en = (f"To renew your free month, attend {en['events']} and enter {en['rooms']} within the month, on any days. Each counts after 5 "
                    "minutes of voice with at least one other member, and the same room counts once. Your counter is in My Castle.")
    else:
        renew_ar = "تجديد الشهر المجاني يتم الآن عن طريق الفريق: راسلي الأستاذة ابتهال من صفحة العضوية."
        renew_en = "Free months are renewed by the team for now: message Ms. Ibtihal from the Membership page."
    if free_month.is_open():
        renew_ar = "الحساب الجديد يحصل على شهر مجاني من يوم التسجيل. " + renew_ar
        renew_en = "A new account gets a free month from the day it is made. " + renew_en
    if is_open():
        d = {"until": c.get("FOUNDING_UNTIL"), "n": c.get("FOUNDING_VISITS"), "pct": c.get("FOUNDING_DISCOUNT")}
        found_ar = ("عرض حتى {until}: انشري رابطكِ الخاص، وعندما يفتحه {n} أشخاص مختلفين تصبحين عضوة مؤسِّسة: وصول كامل لمدة "
                    "{paid} لطالبة الكورس المدفوع و{other} لغيرها، ولقب «مؤسِّسة» الذهبي للأبد، وخصم {pct}% دائم.").format(
                        **d, paid=format_period(c["FOUNDING_DAYS"], "ar"), other=format_period(c["FOUNDING_DAYS_OTHERS"], "ar"))
        found_en = ("Until {until}: share your personal link; when {n} different people open it you become a founding member: full access "
                    "for {paid} if you are a paid-course student or {other} otherwise, the gold Founder title for good, and a "
                    "lifelong {pct}% discount.").format(
                        **d, paid=format_period(c["FOUNDING_DAYS"], "en"), other=format_period(c["FOUNDING_DAYS_OTHERS"], "en"))
    else:
        found_ar, found_en = "انتهى عرض العضوية المؤسِّسة. من حصلت عليه يبقى لها لقبها وخصمها.", \
                             "The founding-member offer has ended. Those who got it keep their title and discount."
    return {"month_ar": renew_ar, "month_en": renew_en, "founding_ar": found_ar, "founding_en": found_en,
            "retake": setting("placement_retake_points"), "restore": setting("streak_restore_points"),
            "lesson": setting("points_lesson"), "task": setting("points_task"), "coach": c["COACH_GOAL_MINUTES"]}


def text_of(article, lang, values=None):
    body = article.a_ar if lang == "ar" else article.a_en
    return body if article.id.startswith("t") and article.id[1:].isdigit() else body.format(**(values or facts()))


def taught():
    """Answers the team wrote to a member and marked «teach Dalila», as articles (newest first)."""
    from ..models import SupportQuestion
    rows = (SupportQuestion.query.filter(SupportQuestion.taught.is_(True), SupportQuestion.answer.isnot(None))
            .order_by(SupportQuestion.id.desc()).limit(200).all())
    return [Article(f"t{r.id}", r.general or "", r.general or "", [], r.answer, r.answer, ()) for r in rows if r.general]


# ---------------------------------------------------------------- search
_MARKS = re.compile(r"[\u064b-\u065f\u0670\u0640]")
_WORD = re.compile(r"[\u0621-\u064a]+|[a-z0-9]+")
_FOLD = str.maketrans("أإآٱىؤئة", "ااااي" + "ويه")
_PREFIX = ("وال", "بال", "فال", "كال", "لل", "ال")
_SUFFIX = ("اتي", "اتك", "ات", "تي", "تك", "ين", "ها", "ه", "ي", "ك")
_STOP_RAW = ("في من على عن الى إلى هل ما ماذا هي هو كيف متى اين أين وين كم لماذا ليش ليه يا انا أنا مع هذا هذه دا دي و او أو ان أن لو "
             "عندي عاوزة عايزة أريد اريد ممكن لا لم ثم بعد قبل كل شنو شو ايش مرة اليوم "
             "the a an is are do does did i my me to of in on for how what when where why can could you your it and or not be with "
             "have want please this that at")


def stem(word):
    """A rough common form of a word: no «ال», no common endings; English plural s."""
    if re.match(r"[a-z0-9]", word):
        return word[:-1] if len(word) > 3 and word.endswith("s") and not word.endswith("ss") else word
    for p in _PREFIX:
        if word.startswith(p) and len(word) - len(p) >= 2:
            word = word[len(p):]
            break
    for s in _SUFFIX:
        if word.endswith(s) and len(word) - len(s) >= 3:
            return word[:-len(s)]
    return word


def words(text):
    text = _MARKS.sub("", (text or "").lower().replace("’", "").replace("'", "")).translate(_FOLD)
    return [stem(w) for w in _WORD.findall(text)]


STOP = set(words(_STOP_RAW))


def _index(article):
    keys = {tuple(words(k)) for k in article.keys} | ({tuple(words(q))} if (q := article.q_ar) else set())
    title = (set(words(article.q_ar)) | set(words(article.q_en))) - STOP
    return [k for k in keys if k], title


_INDEX = {a.id: _index(a) for a in ARTICLES}
_COMMON = {}
for _keys, _title in _INDEX.values():
    for _w in set(_title) | {w for k in _keys for w in k}:
        _COMMON[_w] = _COMMON.get(_w, 0) + 1


def _rare(word):
    """1 for a word of a single article, less for one that many articles use."""
    return 1 / (1 + math.log(max(_COMMON.get(word, 1), 1)))


def search(text, extra=(), limit=6):
    """[(article, score)], best first. `extra` = the team's taught answers."""
    asked = set(words(text))
    if not asked - STOP:
        return []
    out = []
    for a in [*extra, *ARTICLES]:
        keys, title = _INDEX.get(a.id) or _index(a)
        score = 0.0
        for k in keys:                       # a longer phrase is stronger proof than one word
            content = [w for w in k if w not in STOP]
            if content and set(k) <= asked:
                score = max(score, 2 * len(content) + sum(_rare(w) for w in content))
        score += sum(_rare(w) for w in title & asked)
        if a.id not in _INDEX:               # taught answers have no keys: ask for half of the question's words
            share = len(title & asked) / max(len(title), 1)
            score = 6 * share if share >= 0.5 and len(title & asked) >= 2 else 0
        if score:
            out.append((a, score))
    out.sort(key=lambda x: -x[1])
    return out[:limit]


CONFIDENT = 2.3      # one clear key word, or a phrase; less is a guess


def exact(text):
    """The article whose question was pressed as a ready-made button (or typed the same way), else None."""
    want = words(text)
    return next((a for a in ARTICLES if want and want in (words(a.q_ar), words(a.q_en))), None)
