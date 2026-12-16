"""Starter short reads for the Book Club (original texts written for Girls' Castle). Loaded once by `flask init-roles`,
only on a brand-new site: an existing site got its stories copied into the club by the book-club migration."""

STORIES = [
    ("A1", "Amna's New Plant",
     "Amna has a small flat. The flat is quiet. One day, Amna buys a green plant.\n"
     "She puts the plant near the window. Every morning she gives it water.\n"
     "After two weeks, the plant has a small white flower. Amna is very happy.\n"
     "She takes a photo and sends it to her mother. Her mother says, \"Your flat is not quiet now. It has a friend!\"",
     "plant = نبتة\nwindow = نافذة\nwater = ماء / تسقي\nflower = زهرة\nquiet = هادئ",
     "Where does Amna put the plant?\nWhat does she do every morning?\nWhat happens after two weeks?\nDo you have a plant at home?"),
    ("A2", "The Wrong Bus",
     "Last Monday, Sara was late for her first English class. She ran to the bus stop and got on the first bus.\n"
     "After ten minutes, she looked out of the window. The streets were new to her. She was on the wrong bus!\n"
     "Sara felt nervous, but she asked the driver for help in English. \"Excuse me, how can I get to the city library?\"\n"
     "The driver smiled and explained the way. Sara arrived fifteen minutes late, but she was proud. "
     "She told her teacher, \"I was late, but I spoke English with a stranger today!\"",
     "late = متأخرة\nbus stop = موقف الحافلة\nwrong = خطأ\nnervous = متوترة\nproud = فخورة\nstranger = شخص غريب",
     "Why was Sara late?\nHow did she solve the problem?\nWhy was she proud?\nTell a story about a time you were late."),
    ("A2", "Grandmother's Recipe",
     "Every Friday, Hiba visits her grandmother. Her grandmother makes the best bread in the family.\n"
     "One Friday, Hiba asked, \"Can you teach me your recipe?\" Her grandmother laughed. \"There is no paper. The recipe is in my hands.\"\n"
     "So they cooked together. Hiba wrote down every step in a small notebook: flour, water, a little salt, and a lot of patience.\n"
     "Her first bread was not perfect, but her grandmother ate it all. \"Next week,\" she said, \"you will teach me something.\"",
     "recipe = وصفة\nflour = دقيق\nsalt = ملح\npatience = صبر\nstep = خطوة\nperfect = مثالي",
     "What does Hiba's grandmother make?\nWhy is there no written recipe?\nWhat is the secret ingredient?\nWhat could Hiba teach her grandmother?"),
    ("B1", "The Interview",
     "Mona had prepared for weeks. She knew the answers to every question in her notebook, but when she sat in front of the interview panel, her mind went completely blank.\n"
     "For a few seconds nobody spoke. Then Mona took a deep breath and said honestly, \"I'm sorry, I'm a little nervous. Could you repeat the question?\"\n"
     "To her surprise, one of the interviewers smiled. \"Of course. Being honest is a good start.\"\n"
     "The rest of the interview felt more like a conversation. Two days later, Mona received an email offering her the job. "
     "Later, her manager told her that her honesty was the reason they remembered her.",
     "interview panel = لجنة المقابلة\nmind went blank = تشتّت ذهني تمامًا\ntake a deep breath = تأخذ نفسًا عميقًا\nhonestly = بصراحة\noffer = عرض",
     "What happened to Mona at the start of the interview?\nHow did she handle the situation?\nWhy did the company remember her?\nWhat would you do if your mind went blank?"),
    ("B1", "A Message in English",
     "When Nada moved to a new city, she joined an online group for women learning English. For the first month, she only read other people's messages. She was afraid of making mistakes.\n"
     "One evening, a member asked the group, \"What helps you when you feel homesick?\" Nada knew the answer, so she typed slowly: \"I cook my mother's food and I call my sisters.\"\n"
     "Within minutes, five women replied. One shared her own recipe; another said she felt exactly the same.\n"
     "Nada realised that nobody cared about her small grammar mistakes. They cared about what she had to say.",
     "homesick = تشعر بالحنين إلى الوطن\nafraid of = تخاف من\nreplied = ردّت\nrealised = أدركت\ncared about = اهتمّ بـ",
     "Why didn't Nada write messages at first?\nWhat question made her write?\nHow did the group react?\nWhat helps you when you feel homesick?"),
    ("B2", "The Bridge Between Two Languages",
     "For years, Rania worked as a nurse without ever speaking English at work. Then her hospital began receiving international patients, and she was asked to help with translation.\n"
     "At first, she felt like an impostor. Her vocabulary was limited, and she worried that a single misunderstanding could have serious consequences. "
     "Instead of avoiding the task, she started carrying a pocket notebook, writing down every new medical phrase she heard and practising it on her way home.\n"
     "Six months later, a frightened patient from abroad held her hand and thanked her for being \"the only person who made things clear.\" "
     "Rania understood that fluency is not about knowing every word; it is about building a bridge that others can safely cross.",
     "impostor = شخص يشعر أنه ليس في مكانه الصحيح\nconsequences = عواقب\navoiding = تجنّب\nfrightened = خائف\nfluency = الطلاقة\nbridge = جسر",
     "Why did Rania feel like an impostor?\nWhat strategy did she use to improve?\nWhat does the final sentence mean?\nDescribe a time you had to use English for something important."),
]


def seed_stories(db, Book, Story=None):
    """Add the starter short reads when the club and the old library are both empty (never re-adds deleted ones)."""
    if Book.query.first() or (Story is not None and Story.query.first()):
        return 0
    for i, (level, title, body, glossary, questions) in enumerate(STORIES):
        db.session.add(Book(kind="short", status="finished", level=level, title=title, body=body, glossary=glossary,
                            questions=questions, position=i, rights="own"))
    return len(STORIES)
