"""The Book Club that replaced the story library: shelves, short reads, the book PDF (upload, page reader,
downloads), the reading schedule, discussion rooms per book, and the old story links."""
from datetime import timedelta

import pytest

from app.extensions import db
from app.book_catalog import CATALOG, seed_catalog
from app.models import Book, BookPart, BookReader, BookVote, Event, LessonFile, ProgressRecord, Story
from app.models.base import utcnow
from tests.conftest import login
from tests.test_course_media import _pdf_bytes


@pytest.fixture
def media_app(app, tmp_path):
    app.config.update(UPLOAD_FOLDER=str(tmp_path / "uploads"), MEDIA_SYNC=True, MEDIA_CHUNK_MB=1)
    return app


def _book(**kw):
    b = Book(kind="book", title="Alice's Adventures in Wonderland", author="Lewis Carroll", level="B1",
             status="reading", rights="public_domain", summary_en="A girl falls down a rabbit hole.",
             summary_ar="فتاة تسقط في جحر أرنب.", questions="Who is your favourite character?", **kw)
    db.session.add(b)
    db.session.commit()
    return b


def _short(level="A1", title="Amna's New Plant", body="Amna buys a small plant. She waters it every day."):
    b = Book(kind="short", level=level, title=title, body=body, rights="own")
    db.session.add(b)
    db.session.commit()
    return b


def _upload_book_pdf(client, book_id, raw):
    r = client.post("/admin/media/init", json={"book_id": book_id, "filename": "alice.pdf", "size": len(raw)})
    assert r.status_code == 200, r.get_json()
    uid = r.get_json()["upload_id"]
    assert client.post(f"/admin/media/up/{uid}?offset=0", data=raw, content_type="application/octet-stream").status_code == 200
    r = client.post(f"/admin/media/up/{uid}/complete")
    assert r.status_code == 200
    return r.get_json()["file"]


def test_short_reads_and_shelves(app, client, data):
    assert Book.query.filter_by(kind="short").count() == 0     # no AI-written starter stories any more
    assert Story.query.count() == 0
    _book()
    html = client.get("/book-club/").get_data(as_text=True)
    assert "Alice&#39;s Adventures in Wonderland" in html and 'id="short-reads"' not in html
    short = _short()
    _short(level="B1", title="The Interview", body="Sara has a job interview.")
    html = client.get("/book-club/").get_data(as_text=True)
    assert 'id="short-reads"' in html and "Amna&#39;s New Plant" in html
    a1 = client.get("/book-club/?level=A1").get_data(as_text=True)
    assert "Amna&#39;s New Plant" in a1 and "The Interview" not in a1
    # guests read short reads (with read-aloud), like the old library
    page = client.get(f"/book-club/{short.id}").get_data(as_text=True)
    assert "data-listen" in page and "Amna buys a small plant" in page


def test_catalog_is_family_friendly_list_with_legal_sources(app):
    titles = [b["title"] for b in CATALOG]
    assert len(titles) == len(set(titles)) >= 8
    assert "The 7 Habits of Highly Effective People" in titles and "12 Rules for Life: An Antidote to Chaos" in titles
    assert sum(b["status"] == "vote" for b in CATALOG) == 2
    hosts = set()
    for b in CATALOG:
        assert b["external_url"].startswith("https://") and b["summary_ar"] and b["questions"]
        host = b["external_url"].split("/")[2]
        hosts.add(host)
        free = host.endswith(("gutenberg.org", "standardebooks.org"))
        # only public-domain books may ever get a PDF here; modern books are link-only
        assert (b["rights"] == "public_domain") == free, b["title"]
    assert len(hosts) >= 5                                     # varied sources
    with app.app_context():
        assert seed_catalog(db, Book) == len(CATALOG)
        db.session.commit()
        assert seed_catalog(db, Book) == 0                     # safe to re-run


def test_weekly_vote_between_two_books(app, client, data):
    seed_catalog(db, Book)
    db.session.commit()
    a, b = Book.query.filter_by(status="vote").order_by(Book.position).all()
    html = client.get("/book-club/").get_data(as_text=True)
    assert 'id="vote"' in html and a.title in html and "Atomic Habits" not in html   # only the two candidates
    assert client.post(f"/book-club/{a.id}/vote").status_code == 302 and BookVote.query.count() == 0   # guests sign in
    login(client, "member@t.dev")
    client.post(f"/book-club/{a.id}/vote")
    assert [v.book_id for v in BookVote.query] == [a.id]
    client.post(f"/book-club/{b.id}/vote")                    # changing your mind moves the one vote
    assert [v.book_id for v in BookVote.query] == [b.id]
    client.post(f"/book-club/{b.id}/vote")                    # tapping it again takes it back
    assert BookVote.query.count() == 0
    up = Book.query.filter_by(title="Atomic Habits").one()
    client.post(f"/book-club/{up.id}/vote")                   # not a candidate
    assert BookVote.query.count() == 0
    client.post(f"/book-club/{a.id}/vote")
    # a third book cannot join the vote
    client.post("/auth/logout")
    login(client, "admin@t.dev")
    client.post(f"/admin/book-club/{up.id}", data={"action": "save", "kind": "book", "level": up.level, "title": up.title,
                                                   "status": "vote", "rights_ok": "1", "is_published": "1"})
    assert db.session.get(Book, up.id).status == "upcoming"
    admin_html = client.get("/admin/book-club").get_data(as_text=True)
    assert 'value="start"' in admin_html
    # the admin starts the winner: votes reset, the other candidate goes back to the list
    old = _book()
    client.post(f"/admin/book-club/{a.id}", data={"action": "start"})
    assert db.session.get(Book, a.id).status == "reading" and db.session.get(Book, b.id).status == "upcoming"
    assert db.session.get(Book, old.id).status == "finished" and BookVote.query.count() == 0


def test_old_story_links_redirect(app, client, data):
    st = Story(level="A2", title="Old one", body="Text.")
    db.session.add(st)
    db.session.flush()
    b = Book(kind="short", level="A2", title="Old one", body="Text.", legacy_story_id=st.id)
    db.session.add(b)
    db.session.commit()
    r = client.get("/stories?level=A2")
    assert r.status_code == 301 and r.headers["Location"].endswith("/book-club/?level=A2#short-reads")
    r = client.get(f"/stories/{st.id}")
    assert r.status_code == 301 and r.headers["Location"].endswith(f"/book-club/{b.id}")
    assert client.get("/stories/99999").status_code == 404
    login(client, "trainer@t.dev")
    assert client.get("/admin/stories").status_code == 301


def test_short_read_counts_as_progress(app, client, data):
    s = _short()
    assert client.post(f"/book-club/{s.id}/read-short").status_code == 302      # guests are sent to sign in
    login(client, "member@t.dev")
    client.post(f"/book-club/{s.id}/read-short")
    client.post(f"/book-club/{s.id}/read-short")
    assert ProgressRecord.query.filter_by(user_id=data["member"], note=f"Story read: {s.title}").count() == 1


def test_admin_adds_book_only_with_confirmed_rights(app, client, data):
    login(client, "admin@t.dev")
    form = {"kind": "book", "level": "B1", "title": "Pride and Prejudice", "author": "Jane Austen",
            "status": "upcoming", "rights": "public_domain", "is_published": "1",
            "external_url": "javascript:alert(1)"}
    client.post("/admin/book-club", data=form)
    assert not Book.query.filter_by(title="Pride and Prejudice").first()       # rights box not ticked
    client.post("/admin/book-club", data=dict(form, rights_ok="1"))
    b = Book.query.filter_by(title="Pride and Prejudice").first()
    assert b and b.rights == "public_domain" and b.external_url is None        # unsafe links are dropped
    html = client.get(f"/admin/book-club/{b.id}").get_data(as_text=True)
    assert "data-book=" in html and "R2" in html                                # uploader + free-plan warning
    # a book without rights cannot take a PDF
    nb = Book(kind="book", level="B1", title="No rights")
    db.session.add(nb)
    db.session.commit()
    r = client.post("/admin/media/init", json={"book_id": nb.id, "filename": "x.pdf", "size": 100})
    assert r.status_code == 400
    r = client.post("/admin/media/init", json={"book_id": b.id, "filename": "x.mp3", "size": 100})
    assert r.status_code == 400                                                 # PDFs only


def test_member_cannot_manage_books(app, client, data):
    login(client, "member@t.dev")
    assert client.get("/admin/book-club").status_code == 403
    b = _book()
    assert client.post("/admin/media/init", json={"book_id": b.id, "filename": "a.pdf", "size": 10}).status_code == 403


def test_pdf_reader_pages_and_downloads(media_app, client, data):
    b = _book()
    login(client, "admin@t.dev")
    f = _upload_book_pdf(client, b.id, _pdf_bytes(9))
    assert f["status"] == "ready" and f["pages"] == 9
    lf = db.session.get(LessonFile, f["id"])
    assert lf.book_id == b.id and lf.lesson_id is None
    client.post("/auth/logout")

    # guests see the book page but must sign in to read
    page = client.get(f"/book-club/{b.id}").get_data(as_text=True)
    assert "/auth/login" in page
    assert client.get(f"/book-club/{b.id}/read").status_code == 302
    assert client.get(f"/book-club/{b.id}/page/1").status_code == 302

    login(client, "member@t.dev")
    html = client.get(f"/book-club/{b.id}/read").get_data(as_text=True)
    assert f"/book-club/{b.id}/page/1" in html and f"/book-club/{b.id}/page/6" in html
    assert f"/book-club/{b.id}/page/7" not in html                               # a few pages at a time
    html = client.get(f"/book-club/{b.id}/read?page=7").get_data(as_text=True)
    assert f"/book-club/{b.id}/page/9" in html and "Page 7" in html              # text version of these pages
    r = client.get(f"/book-club/{b.id}/page/9")
    assert r.status_code == 200 and r.mimetype == "image/webp" and "private" in r.headers["Cache-Control"]
    assert client.get(f"/book-club/{b.id}/page/10").status_code == 404
    assert client.get(f"/book-club/{b.id}/pdf").status_code == 403              # download not allowed yet
    assert client.get(f"/courses/file/{lf.id}/page/1").status_code == 404        # not reachable as a lesson file
    # she joined: the reader remembers where she stopped
    client.post(f"/book-club/{b.id}/join")
    client.get(f"/book-club/{b.id}/read?page=4")
    assert BookReader.query.filter_by(book_id=b.id, user_id=data["member"]).one().last_page == 4
    assert "from page 4" in client.get(f"/book-club/{b.id}").get_data(as_text=True)
    b.allow_download = True
    db.session.commit()
    r = client.get(f"/book-club/{b.id}/pdf")
    assert r.status_code == 200 and r.mimetype == "application/pdf" and "attachment" in r.headers["Content-Disposition"]


def test_new_pdf_replaces_old_one(media_app, client, data):
    b = _book()
    login(client, "admin@t.dev")
    _upload_book_pdf(client, b.id, _pdf_bytes(2))
    f2 = _upload_book_pdf(client, b.id, _pdf_bytes(3))
    db.session.expire_all()
    assert [x.id for x in LessonFile.query.filter_by(book_id=b.id)] == [f2["id"]]
    client.post(f"/admin/book-club/{b.id}", data={"action": "delete_pdf"})
    assert LessonFile.query.filter_by(book_id=b.id).count() == 0


def test_schedule_parts_and_marking(app, client, data):
    b = _book()
    login(client, "trainer@t.dev")
    first = utcnow().date() + timedelta(days=3)
    client.post(f"/admin/book-club/{b.id}", data={"action": "split", "weeks": "3", "first_date": first.isoformat(), "pages": "90"})
    parts = BookPart.query.filter_by(book_id=b.id).order_by(BookPart.position).all()
    assert [(p.start_page, p.end_page) for p in parts] == [(1, 30), (31, 60), (61, 90)]
    assert parts[2].read_by == first + timedelta(weeks=2)
    client.post(f"/admin/book-club/{b.id}", data={"action": "part", "part_id": parts[0].id, "title": "Chapters 1–3",
                                                  "start_page": "1", "end_page": "30", "read_by": first.isoformat(),
                                                  "questions": "Why did Alice follow the rabbit?"})
    assert db.session.get(BookPart, parts[0].id).title == "Chapters 1–3"
    client.post("/auth/logout")

    login(client, "member@t.dev")
    html = client.get(f"/book-club/{b.id}").get_data(as_text=True)
    assert "Chapters 1–3" in html and "Why did Alice follow the rabbit?" in html and "This week" in html
    client.post(f"/book-club/{b.id}/part/{parts[0].id}")
    reader = BookReader.query.filter_by(book_id=b.id, user_id=data["member"]).one()
    assert reader.done_ids() == {parts[0].id}
    assert ProgressRecord.query.filter_by(user_id=data["member"], note=f"Book Club: {b.title} · Chapters 1–3").count() == 1
    client.post(f"/book-club/{b.id}/part/{parts[0].id}")                         # tap again to undo
    db.session.refresh(reader)
    assert reader.done_ids() == set()
    other = _book()
    other_part = BookPart(book_id=other.id, title="X", position=1)
    db.session.add(other_part)
    db.session.commit()
    assert client.post(f"/book-club/{b.id}/part/{other_part.id}").status_code == 400


def test_discussion_room_for_a_book(app, client, data):
    b = _book()
    part = BookPart(book_id=b.id, title="Chapters 1–3", position=1, start_page=1, end_page=30,
                    read_by=utcnow().date() + timedelta(days=5))
    db.session.add(part)
    db.session.commit()
    login(client, "member@t.dev")
    start = (utcnow() + timedelta(days=2)).strftime("%Y-%m-%dT%H:%M")
    r = client.post("/events/new", data={"book_id": b.id, "book_part_id": part.id, "starts_at": start,
                                         "duration": "45", "capacity": "6"})
    ev = Event.query.filter_by(book_id=b.id).one()
    assert r.status_code == 302 and ev.book_part_id == part.id and ev.room_id and ev.capacity == 6
    assert ev.title == "Book Club: Alice's Adventures in Wonderland · Chapters 1–3"
    html = client.get(f"/book-club/{b.id}").get_data(as_text=True)
    assert f"/events/{ev.id}" in html and "Open a discussion room" in html
    assert f"/events/{ev.id}" in client.get("/book-club/").get_data(as_text=True)
    # a short read cannot get a discussion attached
    s = _short()
    client.post("/events/new", data={"book_id": s.id, "title": "Chat", "starts_at": start})
    assert Event.query.filter_by(title="Chat").one().book_id is None


def test_unpublished_book_hidden_and_search(app, client, data):
    b = _book(is_published=False)
    assert client.get(f"/book-club/{b.id}").status_code == 404
    b.is_published = True
    db.session.commit()
    login(client, "member@t.dev")
    html = client.get("/search?q=Carroll&in=books").get_data(as_text=True)
    assert f"/book-club/{b.id}" in html
    assert client.get("/search?q=Carroll&in=stories").status_code == 200        # old search links


def test_deleting_a_book_keeps_its_discussions(app, client, data):
    b = _book()
    login(client, "admin@t.dev")
    start = (utcnow() + timedelta(days=2)).strftime("%Y-%m-%dT%H:%M")
    client.post("/events/new", data={"book_id": b.id, "starts_at": start})
    client.post(f"/admin/book-club/{b.id}", data={"action": "delete"})
    assert db.session.get(Book, b.id) is None
    ev = Event.query.one()
    assert ev.book_id is None and ev.title.startswith("Book Club:")
