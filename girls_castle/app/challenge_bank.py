"""Ready challenge topics for the weekly schedule, chosen for Arabic speakers (Arabic + English).
The schedule takes the next topic of each skill that has not been used yet, then starts the list again."""


def _c(skill, level, title_en, title_ar, description_en, description_ar, task_en, task_ar):
    return dict(skill=skill, level=level, title_en=title_en, title_ar=title_ar, description_en=description_en,
                description_ar=description_ar, task_en=task_en, task_ar=task_ar)


# Ready topics, chosen for Arabic speakers. The planner takes the next one not used yet.
BANK = {
    "pronunciation": [
        _c("pronunciation", "A1-A2", "P or B? park, bark, people",
           "P أم B؟ park, bark, people",
           "Arabic has no /p/, so 'park' often sounds like 'bark'. /p/ has a puff of air: hold a tissue in front "
           "of your lips, it should move for P and stay still for B.",
           "لا يوجد صوت /p/ في العربية، لذلك تُنطق park كثيرًا مثل bark. صوت /p/ يخرج معه نفَس: ضعي منديلًا أمام "
           "شفتيكِ، يتحرّك مع P ولا يتحرّك مع B.",
           "Record: \"Please pass the purple paper, Bob.\" Send the link to your voice note.",
           "سجّلي: \"Please pass the purple paper, Bob.\" وأرسلي رابط التسجيل."),
        _c("pronunciation", "A1-A2", "V or F? very, fine, have",
           "V أم F؟ very, fine, have",
           "/f/ and /v/ use the same mouth shape (top teeth on the bottom lip). /v/ adds your voice: put a hand on "
           "your throat and feel it buzz.",
           "صوتا /f/ و/v/ لهما شكل الفم نفسه (الأسنان العليا على الشفة السفلى)، لكن /v/ يهتزّ معه الحلق: ضعي يدكِ "
           "على حلقكِ وستشعرين بالاهتزاز.",
           "Record: \"Five very lovely views of the river.\"",
           "سجّلي: \"Five very lovely views of the river.\""),
        _c("pronunciation", "A1-A2", "Ship or sheep? short and long i",
           "Ship أم Sheep؟ الياء القصيرة والطويلة",
           "/ɪ/ (ship, sit, live) is short and relaxed; /iː/ (sheep, seat, leave) is long with a smile. "
           "Mixing them changes the meaning.",
           "الصوت /ɪ/ (ship, sit, live) قصير ومرتخٍ، و/iː/ (sheep, seat, leave) طويل مع ابتسامة. الخلط بينهما "
           "يغيّر المعنى.",
           "Record these pairs: ship / sheep, sit / seat, live / leave, fill / feel.",
           "سجّلي هذه الأزواج: ship / sheep, sit / seat, live / leave, fill / feel."),
        _c("pronunciation", "B1-B2", "-ed endings: /t/, /d/, /ɪd/",
           "نهاية ‎-ed‎: ‏/t/ و/d/ و/ɪd/",
           "Past -ed has three sounds: /t/ after voiceless sounds (walked), /d/ after voiced ones (played), "
           "and /ɪd/ only after t or d (wanted, needed).",
           "نهاية الماضي ‎-ed‎ لها ثلاثة أصوات: /t/ بعد الأصوات المهموسة (walked)، و/d/ بعد المجهورة (played)، "
           "و/ɪd/ فقط بعد t أو d (wanted, needed).",
           "Record 6 sentences about yesterday using: worked, cleaned, visited, watched, called, needed.",
           "سجّلي 6 جمل عن يوم أمس باستخدام: worked, cleaned, visited, watched, called, needed."),
        _c("pronunciation", "B1-B2", "No extra vowel: street, school, spring",
           "بلا حرف زائد: street, school, spring",
           "Arabic speakers often add a vowel before or inside clusters ('istreet', 'sipring'). Start straight "
           "with the s and glide into the next sound.",
           "كثيرًا ما نضيف حرفًا قبل الحروف المتتالية أو بينها (إستريت، سبرينق). ابدئي بحرف s مباشرة وانتقلي بسلاسة "
           "إلى الحرف التالي.",
           "Record: \"Six strong students study in the school in spring.\"",
           "سجّلي: \"Six strong students study in the school in spring.\""),
        _c("pronunciation", "B1-B2", "Word stress: PHOtograph, phoTOgraphy",
           "نبر الكلمة: PHOtograph, phoTOgraphy",
           "In English one syllable is louder and longer. The wrong stress makes a correct word hard to understand. "
           "Listen for the strong beat and clap it.",
           "في الإنجليزية مقطع واحد أعلى وأطول من غيره. النبر الخاطئ يجعل الكلمة الصحيحة صعبة الفهم. استمعي للمقطع "
           "القوي وصفّقي معه.",
           "Record: photograph, photography, photographic; comfortable, vegetable, interesting.",
           "سجّلي: photograph, photography, photographic; comfortable, vegetable, interesting."),
        _c("pronunciation", "B1-B2", "Linking words: an apple, turn it off",
           "وصل الكلمات: an apple, turn it off",
           "Fluent speakers join a final consonant to the next vowel: 'turn it off' sounds like 'tur-ni-toff'. "
           "This makes you sound natural and helps you understand fast speech.",
           "المتحدثون بطلاقة يصلون الحرف الساكن الأخير بالحرف المتحرك بعده: turn it off تُسمع tur-ni-toff. هذا يجعل "
           "كلامكِ طبيعيًا ويساعدكِ على فهم الكلام السريع.",
           "Record: \"Pick it up, put it on, and turn it off at eleven.\"",
           "سجّلي: \"Pick it up, put it on, and turn it off at eleven.\""),
        _c("pronunciation", "B1-B2", "Question intonation: up or down?",
           "نغمة السؤال: صعودًا أم نزولًا؟",
           "Yes/no questions usually go up at the end (Are you ready?↗). Wh- questions usually go down "
           "(Where do you live?↘).",
           "أسئلة نعم/لا ترتفع نغمتها في آخرها عادة (Are you ready?↗)، وأسئلة Wh تنخفض (Where do you live?↘).",
           "Record 3 yes/no questions and 3 wh- questions you would ask a new friend.",
           "سجّلي 3 أسئلة نعم/لا و3 أسئلة Wh تسألينها لصديقة جديدة."),
    ],
    "shadowing": [
        _c("shadowing", "A1-A2", "Introducing yourself",
           "التعريف بنفسكِ",
           "Play the clip every day. Day 1-2: listen with the transcript. Day 3-5: speak with the speaker at the "
           "same time. Day 6-7: record yourself and compare.",
           "شغّلي المقطع كل يوم. اليوم 1-2: استمعي مع النص. اليوم 3-5: تكلّمي مع المتحدثة في الوقت نفسه. "
           "اليوم 6-7: سجّلي صوتكِ وقارني.",
           "Send a recording of you introducing yourself in the same rhythm (30-60 seconds).",
           "أرسلي تسجيلًا تعرّفين فيه بنفسكِ بالإيقاع نفسه (30 إلى 60 ثانية)."),
        _c("shadowing", "B1-B2", "Ordering at a café",
           "الطلب في المقهى",
           "A short café conversation. Copy the speaker's speed, pauses and polite tone (Could I have..., "
           "I'd like...).",
           "محادثة قصيرة في مقهى. قلّدي سرعة المتحدثة ووقفاتها ونبرتها المهذّبة (Could I have…، I'd like…).",
           "Record the customer's lines, then one new order of your own.",
           "سجّلي جمل الزبونة، ثم طلبًا جديدًا من عندكِ."),
        _c("shadowing", "B1-B2", "A phone call",
           "مكالمة هاتفية",
           "Phone calls are hard because there is no face to help. Shadow a short call: greeting, asking, "
           "confirming, saying goodbye.",
           "المكالمات صعبة لأنكِ لا ترين الوجه. قلّدي مكالمة قصيرة: التحية، السؤال، التأكيد، الوداع.",
           "Record yourself shadowing the whole call once without stopping.",
           "سجّلي نفسكِ وأنتِ تقلّدين المكالمة كاملة مرة واحدة دون توقّف."),
        _c("shadowing", "B1-B2", "Telling a short story",
           "رواية قصة قصيرة",
           "A one-minute personal story in the past. Notice how the speaker slows down for the important part "
           "and links the words.",
           "قصة شخصية مدتها دقيقة بصيغة الماضي. لاحظي كيف تبطئ المتحدثة عند الجزء المهم وكيف تصل الكلمات.",
           "Shadow the story, then tell one short story of your own in the same style.",
           "قلّدي القصة، ثم احكي قصة قصيرة من عندكِ بالأسلوب نفسه."),
        _c("shadowing", "B1-B2", "Answering a job interview question",
           "إجابة سؤال في مقابلة عمل",
           "\"Tell me about yourself.\" Shadow a clear, confident answer: calm speed, strong words stressed, "
           "short pauses.",
           "\"Tell me about yourself.\" قلّدي إجابة واضحة وواثقة: سرعة هادئة، نبر على الكلمات المهمة، ووقفات قصيرة.",
           "Record your own answer (about one minute) after a week of shadowing.",
           "سجّلي إجابتكِ أنتِ (حوالي دقيقة) بعد أسبوع من التقليد."),
        _c("shadowing", "B2-C1", "Giving your opinion",
           "إبداء الرأي",
           "A short opinion talk (I believe..., On the other hand...). Copy how the speaker moves up and down to "
           "show contrast.",
           "حديث قصير عن رأي (I believe…، On the other hand…). قلّدي كيف ترفع المتحدثة صوتها وتخفضه لتُظهر المقارنة.",
           "Shadow the clip, then record your opinion on the same topic in one minute.",
           "قلّدي المقطع، ثم سجّلي رأيكِ في الموضوع نفسه خلال دقيقة."),
    ],
    "grammar": [
        _c("grammar", None, "Present perfect or past simple?",
           "المضارع التام أم الماضي البسيط؟",
           "A short lesson with the trainer, then a live room where you practise in small groups: "
           "I have visited... (experience) vs I visited... last year (finished time).",
           "درس قصير مع المدرّبة، ثم غرفة مباشرة تتدرّبن فيها في مجموعات صغيرة: I have visited… (تجربة) "
           "مقابل I visited… last year (زمن منتهٍ).",
           "Write 5 true sentences: 3 with the present perfect and 2 with the past simple.",
           "اكتبي 5 جمل صحيحة عنكِ: 3 بالمضارع التام و2 بالماضي البسيط."),
        _c("grammar", None, "A, an or the?",
           "‏a أم an أم the؟",
           "Articles are the most common mistake for Arabic speakers. Learn when to use a/an (first time), "
           "the (we both know it) and no article (general ideas).",
           "أدوات التعريف والتنكير أكثر خطأ شائع عند المتحدثات بالعربية. تعلّمي متى نستخدم a/an (أول مرة) "
           "وthe (نعرفه كلانا) وبلا أداة (الأفكار العامة).",
           "Describe your room in 6 sentences, using a, an and the correctly.",
           "صفي غرفتكِ في 6 جمل مستخدمةً a وan وthe بشكل صحيح."),
        _c("grammar", None, "In, on or at? Time words",
           "‏in أم on أم at؟ مع الوقت",
           "at 5 o'clock, on Monday, in December: one clear rule with lots of speaking practice in the live room.",
           "at 5 o'clock وon Monday وin December: قاعدة واحدة واضحة مع تدريب كثير على الكلام في الغرفة المباشرة.",
           "Write your weekly routine in 6 sentences with in, on and at.",
           "اكتبي روتينكِ الأسبوعي في 6 جمل باستخدام in وon وat."),
        _c("grammar", None, "Will or going to?",
           "‏will أم going to؟",
           "Plans you have already made (I'm going to start a course) vs quick decisions and predictions "
           "(I'll help you!).",
           "الخطط التي قرّرتِها مسبقًا (I'm going to start a course) مقابل القرارات السريعة والتوقّعات (I'll help you!).",
           "Write 3 plans for next month with going to and 3 promises with will.",
           "اكتبي 3 خطط للشهر القادم بـ going to و3 وعود بـ will."),
        _c("grammar", None, "Asking questions correctly",
           "طرح الأسئلة بشكل صحيح",
           "Do/does/did and word order: 'Where do you work?' not 'Where you work?'. We practise asking each other "
           "in the live room.",
           "do/does/did وترتيب الكلمات: ‏'Where do you work?' وليس 'Where you work?'. نتدرّب على سؤال بعضنا في الغرفة المباشرة.",
           "Write 6 questions you would ask a new colleague.",
           "اكتبي 6 أسئلة تسألينها لزميلة جديدة."),
        _c("grammar", None, "Should, must, have to",
           "‏should وmust وhave to",
           "Advice (you should), strong rules (you must) and what is necessary (I have to). Real examples from "
           "home, study and work.",
           "النصيحة (you should) والقواعد الصارمة (you must) وما هو ضروري (I have to). أمثلة حقيقية من البيت والدراسة والعمل.",
           "Write 5 pieces of advice for a new member of the Castle.",
           "اكتبي 5 نصائح لعضوة جديدة في القلعة."),
        _c("grammar", None, "If I study, I will...: first conditional",
           "‏If I study, I will…: الشرط الأول",
           "Real possibilities in the future: If + present, will + verb. Then we chain conditionals together in "
           "a fun group game.",
           "احتمالات حقيقية في المستقبل: If + مضارع، will + فعل. ثم نربط الجمل الشرطية في لعبة جماعية ممتعة.",
           "Write a chain of 5 conditional sentences (If I wake up early, I will...).",
           "اكتبي سلسلة من 5 جمل شرطية (If I wake up early, I will…)."),
        _c("grammar", None, "Bigger, the biggest: comparing",
           "المقارنة: bigger وthe biggest",
           "Comparatives and superlatives, including more/most and the irregular good-better-best.",
           "صيغ المقارنة والتفضيل، ومنها more/most والشاذّة good-better-best.",
           "Compare two cities you know in 6 sentences.",
           "قارني بين مدينتين تعرفينهما في 6 جمل."),
    ],
}
