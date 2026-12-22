"""The slim tower cards (partials/_tower_bar.html) sit at the top of every member page so she can switch towers
from anywhere; the page's own tower wears the gold "You are here" badge. Visitors, admin pages, sign-in pages and
pages that already show the large cards don't get the bar."""
import re

from app.towers import tower_for
from tests.conftest import login
from tests.test_voice import Fresh


def _bar(html):
    m = re.search(r'<nav class="tw-bar".*?</nav>', html, re.S)
    return m.group(0) if m else None


def _here(bar):
    m = re.search(r'aria-current="true">.*?<strong>Tower (\d)</strong>', bar, re.S)
    return int(m.group(1)) if m else 0


def test_bar_on_member_pages_with_current_tower(app, data):
    from app.extensions import db
    from app.towers import save_open_towers
    save_open_towers((1, 2, 3, 4)); db.session.commit()      # towers 2-4 start closed (see test_closed_towers.py)
    m = Fresh(app.test_client()); login(m, "member@t.dev")
    for url, here in (("/events/", 1), ("/community/", 1), ("/book-club/", 3), ("/practice/", 1),
                      ("/placement/", 2), ("/search?q=a", 0), ("/", 0)):
        r = m.get(url, follow_redirects=True)
        bar = _bar(r.get_data(as_text=True))
        assert bar, url
        assert bar.count('class="tw-card"') == 4 and "/tower/4/" in bar, url
        assert _here(bar) == here, url
        assert bar.count("tw-here") == (1 if here else 0), url


def test_no_bar_for_visitors_admin_or_pages_with_big_cards(app, data):
    guest = Fresh(app.test_client())
    assert _bar(guest.get("/events/").get_data(as_text=True)) is None
    m = Fresh(app.test_client()); login(m, "member@t.dev")
    for url in ("/tower/1/", "/learning/", "/my-castle/"):
        html = m.get(url, follow_redirects=True).get_data(as_text=True)
        assert _bar(html) is None and 'class="tw-nav"' in html, url      # the large cards, not twice
    a = Fresh(app.test_client()); login(a, "admin@t.dev")
    assert _bar(a.get("/admin/").get_data(as_text=True)) is None


def test_tower_for_follows_course_tower():
    class P:
        tower = 2
    assert tower_for("courses.course", P()) == 2
    assert tower_for("courses.course") == 1
    assert tower_for("bookclub.index") == 3
    assert tower_for("main.home") == 0
