"""Towers 2-4 are closed for now (Abeer 2026-12-20: a real Tower 1 course batch first, Tower 2 a month later, then 3 and 4).
A closed tower keeps its card with a "Closed" badge and no link, for members and visitors; the team keeps the link.
A signed-in member who opens a closed tower's URL goes to her own page; deeper pages still open. The admin opens a tower at Admin > Members > Open towers."""
from app.extensions import db
from app.towers import open_towers, save_open_towers
from tests.conftest import login
from tests.test_voice import Fresh


def _links(html, n):
    return f'href="/tower/{n}/"' in html


def test_default_only_tower_1_open(app, data):
    assert open_towers() == (1,)
    guest = Fresh(app.test_client())
    home = guest.get("/").get_data(as_text=True)
    assert _links(home, 1) and not any(_links(home, n) for n in (2, 3, 4))
    assert home.count("Closed for now") == 3 and "cv-plaque cv-closed" in home
    m = Fresh(app.test_client()); login(m, "member@t.dev")
    for url in ("/tower/1/", "/events/", "/my-castle/"):
        html = m.get(url).get_data(as_text=True)
        assert _links(html, 1), url
        assert not any(_links(html, n) for n in (2, 3, 4)), url
        assert 'class="tw-closed">Closed<' in html, url
    r = m.get("/tower/3/")                                 # a closed tower sends her to her own page
    assert r.status_code == 302 and r.headers["Location"].endswith("/my-castle/")
    assert m.get("/community/").status_code == 200         # deeper direct links still work


def test_team_keeps_links_on_closed_cards(app, data):
    t = Fresh(app.test_client()); login(t, "trainer@t.dev")
    html = t.get("/events/").get_data(as_text=True)
    assert all(_links(html, n) for n in (1, 2, 3, 4)) and "tw-card-closed" in html


def test_admin_opens_tower_2(app, data):
    a = Fresh(app.test_client()); login(a, "admin@t.dev")
    assert a.get("/admin/towers").status_code == 200
    r = a.post("/admin/towers", data={"open": ["1", "2"]}, follow_redirects=True)
    assert r.status_code == 200
    m = Fresh(app.test_client()); login(m, "member@t.dev")
    html = m.get("/events/").get_data(as_text=True)
    assert _links(html, 2) and not _links(html, 3)
    m2 = Fresh(app.test_client()); login(m2, "member@t.dev")
    assert Fresh(app.test_client()).get("/admin/towers").status_code in (302, 403)
    save_open_towers((1, 2, 3, 4)); db.session.commit()
    assert open_towers() == (1, 2, 3, 4)
