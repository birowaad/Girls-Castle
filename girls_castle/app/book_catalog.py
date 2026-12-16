"""The Book Club's starting list: well-known, family-friendly English books, each with a legal source.

- Books still under copyright are LINK ONLY: the club never uploads their PDF. The link goes to a library
  (Open Library / Internet Archive lending) or the publisher's own page.
- Public-domain classics link to Project Gutenberg or Standard Ebooks, and an admin may upload their PDF.
Added once by the migration that introduced weekly voting (later edits happen in Admin → Book Club).
The first two books are the first weekly vote.
"""

CATALOG = [
    dict(title="The 7 Habits of Highly Effective People", author="Stephen R. Covey", level="B2", status="vote",
         rights=None, rights_note="FranklinCovey (publisher's page) · under copyright",
         external_url="https://www.franklincovey.com/7-habits-book/",
         summary_en="A classic guide to personal and professional effectiveness built on seven habits, from being proactive to 'sharpening the saw'.",
         summary_ar="كتاب كلاسيكي عن الفاعلية في الحياة والعمل، مبني على سبع عادات تبدأ بالمبادرة وتنتهي بتجديد الذات.",
         questions="Which of the seven habits do you already practise?\nWhat does 'begin with the end in mind' mean for you this year?\nShare one small change you will try this week."),
    dict(title="12 Rules for Life: An Antidote to Chaos", author="Jordan B. Peterson", level="C1", status="vote",
         rights=None, rights_note="Penguin (publisher's page) · under copyright",
         external_url="https://www.penguin.co.uk/books/290453/12-rules-for-life-by-peterson-jordan-b/9780141988511",
         summary_en="Twelve practical principles for living with responsibility and meaning, explained through psychology and stories.",
         summary_ar="اثنتا عشرة قاعدة عملية لحياة فيها مسؤولية ومعنى، يشرحها الكاتب بعلم النفس والقصص.",
         questions="Which rule surprised you the most, and why?\nWhat does 'compare yourself to who you were yesterday' look like in your life?\nWhich rule would you share with a friend?"),
    dict(title="Atomic Habits", author="James Clear", level="B1", status="upcoming",
         rights=None, rights_note="Penguin (publisher's page) · under copyright",
         external_url="https://www.penguin.com.au/books/atomic-habits-9781847941831",
         summary_en="How tiny changes, repeated every day, add up to remarkable results, with simple steps to build good habits and break bad ones.",
         summary_ar="كيف تصنع التغييرات الصغيرة المتكررة كل يوم نتائج كبيرة، مع خطوات بسيطة لبناء العادات الجيدة وترك السيئة.",
         questions="Which habit would you like to build, and what is the smallest first step?\nHow can you make a good habit 'obvious' at home?"),
    dict(title="Mindset: The New Psychology of Success", author="Carol S. Dweck", level="B2", status="upcoming",
         rights=None, rights_note="Open Library (borrow from the library) · under copyright",
         external_url="https://openlibrary.org/works/OL2003465W",
         summary_en="The difference between a fixed and a growth mindset, and how believing you can improve changes learning, work and relationships.",
         summary_ar="الفرق بين العقلية الثابتة وعقلية النمو، وكيف يغيّر إيمانك بقدرتك على التحسّن تعلّمكِ وعملكِ وعلاقاتك.",
         questions="Describe a time you had a fixed mindset. What would a growth mindset have said?\nHow can a growth mindset help you learn English?"),
    dict(title="Man's Search for Meaning", author="Viktor E. Frankl", level="B2", status="upcoming",
         rights=None, rights_note="Open Library (borrow from the library) · under copyright",
         external_url="https://openlibrary.org/search?q=Man%27s+Search+for+Meaning+Frankl",
         summary_en="A psychiatrist's reflections on finding purpose even in the hardest circumstances, and the ideas of logotherapy.",
         summary_ar="تأملات طبيب نفسي في إيجاد المعنى والهدف حتى في أصعب الظروف، وأفكار العلاج بالمعنى.",
         questions="What gives your life meaning today?\nFrankl says we can choose our attitude. Do you agree? Give an example."),
    dict(title="As a Man Thinketh", author="James Allen", level="B1", status="upcoming",
         rights="public_domain", rights_note="Project Gutenberg #4507 · public domain",
         external_url="https://www.gutenberg.org/ebooks/4507",
         summary_en="A short classic essay (about 40 pages) on how our thoughts shape our character, health and circumstances. Ideal for a one-week read.",
         summary_ar="مقالة كلاسيكية قصيرة (نحو 40 صفحة) عن أثر أفكارنا في أخلاقنا وصحتنا وظروفنا. مناسبة لقراءة في أسبوع واحد.",
         questions="Which sentence from the book would you write on your wall?\nDo our thoughts really shape our circumstances? Give an example."),
    dict(title="Meditations", author="Marcus Aurelius (tr. George Long)", level="B2", status="upcoming",
         rights="public_domain", rights_note="Standard Ebooks · public domain",
         external_url="https://standardebooks.org/ebooks/marcus-aurelius/meditations/george-long",
         summary_en="The private notes of a Roman emperor on self-discipline, calm and doing your duty: short passages, easy to read a few at a time.",
         summary_ar="ملاحظات شخصية لإمبراطور روماني عن الانضباط والهدوء وأداء الواجب، في فقرات قصيرة يسهل قراءة بعضها كل يوم.",
         questions="Choose one passage and explain it in your own words.\nHow do you stay calm when things go wrong?"),
    dict(title="Self-Help", author="Samuel Smiles", level="B2", status="upcoming",
         rights="public_domain", rights_note="Project Gutenberg #935 · public domain",
         external_url="https://www.gutenberg.org/ebooks/935",
         summary_en="The 1859 classic on perseverance and hard work, told through the lives of inventors, artists and ordinary people.",
         summary_ar="الكتاب الكلاسيكي (1859) عن المثابرة والاجتهاد، يرويه الكاتب من خلال سِيَر مخترعين وفنانين وأناس عاديين.",
         questions="Which life story in the book inspired you?\nIs hard work enough to succeed today?"),
    dict(title="Little Women", author="Louisa May Alcott", level="B1", status="upcoming",
         rights="public_domain", rights_note="Standard Ebooks · public domain",
         external_url="https://standardebooks.org/ebooks/louisa-may-alcott/little-women",
         summary_en="Four sisters grow up together, each with her own dreams, through kindness, family and hard times.",
         summary_ar="أربع أخوات يكبرن معًا، لكل واحدة أحلامها، في قصة عن اللطف والعائلة والأوقات الصعبة.",
         questions="Which sister are you most like, and why?\nWhat does the book say about ambition and family?"),
    dict(title="Anne of Green Gables", author="L. M. Montgomery", level="B1", status="upcoming",
         rights="public_domain", rights_note="Project Gutenberg #45 · public domain",
         external_url="https://www.gutenberg.org/ebooks/45",
         summary_en="An imaginative, talkative orphan girl finds a home and a place in a small community.",
         summary_ar="فتاة يتيمة كثيرة الخيال والكلام تجد بيتًا ومكانًا لها في مجتمع صغير.",
         questions="What do you like most about Anne?\nHow does imagination help Anne in hard moments?"),
]


def seed_catalog(db, Book):
    """Add any catalog book that is missing (by title). Used by `flask seed` and tests; production gets the
    list from the migration. A second vote is never opened while one is running."""
    existing = {t for (t,) in db.session.query(Book.title).filter_by(kind="book")}
    voting = Book.query.filter_by(status="vote").count()
    added = 0
    for i, b in enumerate(CATALOG):
        if b["title"] in existing:
            continue
        status = "upcoming" if (voting and b["status"] == "vote") else b["status"]
        db.session.add(Book(kind="book", position=i + 1, is_published=True, allow_download=False,
                            **{**b, "status": status}))
        added += 1
    return added
