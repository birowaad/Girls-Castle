from html import unescape


def test_verify_homepage_structure(app, client):
    html = unescape(client.get('/').get_data(as_text=True))
    checks = {
        'platform-sidebar': 'platform-sidebar' in html,
        'platform-top-nav': 'platform-top-nav' in html,
        'platform-layout': 'platform-layout' in html,
        'castle-hero': 'castle-hero' in html,
        'featured-banner': 'featured-banner' in html,
        'tower-grid': 'tower-grid' in html,
        'tower-card--primary': 'tower-card--primary' in html,
        'tower-status-badge': 'tower-status-badge' in html,
        'featured-banner-badge': 'featured-banner-badge' in html,
        'Four Towers text': 'Four Towers' in html or 'أبراج' in html,
        'Speaking Courses text': 'Speaking Courses' in html or 'دورات المحادثة' in html,
        'Way to Speak text': 'Way to Speak' in html or 'طريق التكلّم' in html,
        'Community text': 'Community' in html or 'المجتمع' in html,
        'Challenges text': 'Challenges' in html or 'التنمية' in html,
        'Coming soon text': 'Coming soon' in html or 'قريبًا' in html,
    }
    failed = [name for name, result in checks.items() if not result]
    for name, result in checks.items():
        print(('✅' if result else '❌') + ' ' + name)
    assert not failed, f'Failed: {failed}'


def test_verify_tower_pages_structure(app, client):
    html1 = unescape(client.get('/tower/1/').get_data(as_text=True))
    assert 'platform-sidebar' in html1
    assert 'platform-top-nav' in html1
    assert 'featured-banner' in html1
    assert 'tower-level' in html1
    assert 'Courses & Enrolment' in html1 or 'الدورات والتسجيل' in html1
    assert 'Events' in html1 or 'الفعاليات' in html1
    assert 'Training Room' in html1 or 'غرفة التدريب' in html1
    assert 'Members' in html1 or 'العضوات' in html1
    assert 'Speaking Coach' in html1 or 'مدرّبة المحادثة' in html1

    html3 = unescape(client.get('/tower/3/').get_data(as_text=True))
    assert 'platform-sidebar' in html3
    assert 'platform-top-nav' in html3
    assert 'Under development' in html3 or 'قريبًا' in html3


def test_verify_arabic_rtl(app, client):
    # Set language via session cookie like the app does
    client.get('/lang/ar')
    html_ar = unescape(client.get('/').get_data(as_text=True))
    assert 'platform-sidebar' in html_ar
    assert 'platform-top-nav' in html_ar
    assert 'tower-grid' in html_ar
    assert 'أبراج' in html_ar or 'البرج' in html_ar