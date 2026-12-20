"""Admin navigation: grouped drop-down menus, role-aware, current page marked."""
from tests.conftest import login
from app.admin.nav import GROUPS, DIRECT


def _page(client, url):
    r = client.get(url)
    assert r.status_code == 200, url
    return r.get_data(as_text=True)


def test_admin_sees_every_group(client, data):
    login(client, "admin@t.dev")
    html = _page(client, "/admin/")
    assert html.count('<details class="admin-menu') == 4
    for href in ("/admin/members", "/admin/programs", "/admin/instructors", "/admin/community",
                 "/admin/placements", "/admin/certificates", "/admin/signatures", "/admin/featured",
                 "/admin/book-club", "/admin/resources", "/admin/reviews", "/admin/batches", "/admin/teach"):
        assert f'href="{href}"' in html, href
    # the overview link is the current page
    assert 'href="/admin/" aria-current="page"' in html


def test_trainer_menu_hides_staff_pages(client, data):
    login(client, "trainer@t.dev")
    html = _page(client, "/admin/teach")
    assert 'href="/admin/members"' not in html
    assert 'href="/admin/community"' not in html
    assert 'href="/admin/programs"' not in html
    assert 'href="/admin/batches"' in html and 'href="/admin/certificates"' in html
    assert html.count('<details class="admin-menu') == 3  # the community & team group is empty for trainers


def test_current_group_is_marked_on_sub_pages(client, data):
    login(client, "admin@t.dev")
    html = _page(client, f"/admin/batches/{data['batch']}")
    assert 'class="admin-menu is-current"' in html
    assert 'href="/admin/batches" aria-current="page"' in html
    # page-specific actions live in their own labelled group, apart from the admin menu
    assert 'class="page-actions" role="group"' in html
    assert html.index('class="admin-nav') < html.index('class="page-actions"')


def test_menu_lists_only_existing_pages(app):
    names = [e[0] for e in DIRECT] + [e[0] for _, entries in GROUPS for e in entries]
    assert len(names) == len(set(names))
    simple = {r.endpoint for r in app.url_map.iter_rules()
              if r.endpoint.startswith("admin.") and "GET" in r.methods and not r.arguments}
    # every parameter-free admin page is reachable from the menu
    missing = simple - set(names) - {"admin.batch_form", "admin.program_form", "admin.member_new", "admin.stories"}  # stories: old address, redirects
    assert not missing, missing


def test_arabic_and_english_labels(client, data):
    from flask import g
    from app.extensions import db
    from app.models import User
    login(client, "admin@t.dev")
    for lang, label in (("ar", "الدورات والدفعات"), ("en", "Courses &amp; batches")):
        db.session.get(User, data["admin"]).preferred_language = lang
        db.session.commit()
        g.pop("lang", None)  # the test app context is shared between requests
        html = _page(client, "/admin/")
        assert label in html and ('dir="rtl"' in html) == (lang == "ar")
