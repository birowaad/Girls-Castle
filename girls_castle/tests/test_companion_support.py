"""Dalila: what she knows, how she answers with and without the AI, passing a question on to the team, Telegram."""
import json
import re
import urllib.error
from datetime import timedelta
from unittest import mock

import pytest

from app.companion import articles, brain
from app.companion.knowledge import PAGES
from app.extensions import db
from app.models import AbsenceNudge, Notification, SupportQuestion, User
from app.models.base import utcnow
from app.telegram import bot
from tests.conftest import login


@pytest.fixture(autouse=True)
def _fresh():
    brain._resting.clear()


def ask(client, text, **extra):
    return client.post("/companion/ask", json={"text": text, **extra}).get_json()


def ai(content):
    fake = mock.MagicMock()
    fake.__enter__.return_value.read.return_value = json.dumps({"choices": [{"message": {"content": content}}]}).encode()
    return mock.patch("urllib.request.urlopen", return_value=fake)


# ---------------------------------------------------------------- what she knows
def test_every_article_is_complete_and_its_pages_open(app, client, data):
    login(client, "member@t.dev")
    values = articles.facts()
    assert len({a.id for a in articles.ARTICLES}) == len(articles.ARTICLES)
    for a in articles.ARTICLES:
        for lang in ("ar", "en"):
            said = articles.text_of(a, lang, values)
            assert said and "{" not in said and len(said.split()) <= 95, (a.id, lang, len(said.split()))
        assert set(a.pages) <= set(PAGES), a.id
    for path in PAGES:
        assert client.get(path, follow_redirects=True).status_code == 200, path


@pytest.mark.parametrize("text,want", [
    ("المايك ما شغال معاي", "mic"), ("ليه ما بسمعوني في الغرفة", "mic"), ("My mic is not working", "mic"),
    ("وين القى كورسي", "my_course"), ("نسيت كلمة السر", "password"), ("I forgot my password", "password"),
    ("رفيقتي ما جات المكالمة", "partner_absent"), ("كيف أدعو صديقتي لفعالية", "invite"), ("شنو عجلة الأسئلة؟", "wheel"),
    ("متى الاقي شهادتي", "certificate"), ("كيف اربط التلغرام", "telegram"), ("ما بتصلني التذكيرات", "telegram"),
    ("كيف يتجدد الشهر المجاني", "free_month"), ("بكم الاشتراك", "membership"), ("حولت المبلغ كيف أأكد الدفع", "pay"),
    ("انقطعت الشعلة كيف أستعيدها", "streak"), ("كيف أثبت التطبيق في جوالي", "install"), ("دقايقي ما اتحسبت في الغرفة", "time_counted"),
    ("أنجزت المهمة وما اتحسبت", "task_not_counted"), ("هل المكالمة بتتسجل؟", "recording_privacy"),
    ("ممكن أعيد اختبار المستوى؟", "retake"), ("الصوت بيتقطع والنت ضعيف", "connection"), ("لازم أفتح الكاميرا؟", "camera_screen"),
    ("عندي اقتراح للموقع", "suggest"), ("how do I add friends", "friends"), ("كيف احذف تسجيل المهمة", "rerecord"),
    ("كيف اكسب نقاط اكثر", "points"), ("في واحدة ضايقتني في الغرفة", "behaviour"), ("داير أفتح فعالية براي", "host_event"),
    ("الآيفون بيقفل الصوت لما أقفل الشاشة", "iphone"), ("How do I join a session?", "join_event"),
    ("وين ألقى استبيان الكورس؟", "course_survey"), ("كيف أسحب رأيي في الكورس", "course_testimonial"),
])
def test_members_own_words_find_the_right_article(app, text, want):
    found = articles.search(text)
    assert found and found[0][0].id == want and found[0][1] >= articles.CONFIDENT, [(a.id, round(s, 1)) for a, s in found]


@pytest.mark.parametrize("text", ["ما رأيك في الطقس؟", "متى يرجع لي المبلغ لو انسحبت بسبب السفر؟", "what is the capital of France"])
def test_she_does_not_guess(app, client, data, text):
    d = ask(client, text)
    assert d["solved"] is False and not d["links"], d


def test_numbers_come_from_the_live_settings(app, client, data):
    from app import free_month
    free_month.save_settings(6, 3, None, True)
    db.session.commit()
    assert "6 فعاليات" in ask(client, "كيف يتجدد شهري المجاني؟")["reply"]


# ---------------------------------------------------------------- answering
def test_ready_questions_are_answered_without_the_ai(app, client, data):
    app.config["OPENROUTER_API_KEY"] = "k"
    login(client, "member@t.dev")
    page = client.get("/companion/").get_data(as_text=True)
    ready = re.findall(r"data-cmp-q>([^<]+)</button>", page)
    assert len(ready) == 4
    with mock.patch("urllib.request.urlopen") as call:
        for q in ready:
            d = ask(client, q.replace("&#39;", "'"))
            assert d["solved"] and not d["ai"], q
    call.assert_not_called()


def test_ai_gets_the_articles_but_never_her_name_or_contacts(app, client, data):
    app.config["OPENROUTER_API_KEY"] = "test-key"
    login(client, "member@t.dev")
    said = '{"reply": "**افتحي** صفحة الفعاليات.", "links": ["/events/", "https://evil.example"], "solved": true}'
    with ai(said) as call:
        d = ask(client, "عاوزة احجز فعالية بكرة، رقمي +249 912 345 678 وبريدي sara@x.com",
                history=[{"role": "companion", "text": "أهلًا"}], page="/my-castle/")
    assert d["ai"] and d["solved"] and d["reply"] == "افتحي صفحة الفعاليات." and [x["url"] for x in d["links"]] == ["/events/"]
    sent = json.loads(call.call_args[0][0].data)
    system, rest = sent["messages"][0]["content"], sent["messages"][1:]
    assert articles.BY_ID["join_event"].q_ar in system and rest[0]["role"] == "user"
    everything = json.dumps(sent, ensure_ascii=False)
    assert "Sara" not in everything and "912" not in everything and "sara@x.com" not in everything and "member@t.dev" not in everything


def test_cloudflare_first_and_a_failing_model_is_left_alone(app, client, data):
    app.config.update(CLOUDFLARE_ACCOUNT_ID="a" * 32, CLOUDFLARE_AI_TOKEN="t", OPENROUTER_API_KEY="k")
    with mock.patch("urllib.request.urlopen", side_effect=urllib.error.URLError("down")) as call:
        d = ask(client, "المايك ما شغال معاي")
        assert "cloudflare" in call.call_args_list[0][0][0].full_url and call.call_count == 2
        assert d["solved"] and not d["ai"] and "جرّبي الميكروفون" in d["reply"]       # the ready answer
        ask(client, "المايك ما شغال معاي يا دليلة")
        assert call.call_count == 2                                                       # nobody waits for it again


@pytest.mark.parametrize("raw,reply", [
    ('<think>hm</think>{"reply": "نعم", "links": [], "solved": true}', "نعم"), ("مجرد نص", "مجرد نص"),
    ('{"reply": "سطر", "links": ["/eve', "سطر"), ('{"reply": "', None), ('{"reply": 5}', None), ("", None)])
def test_odd_model_answers(raw, reply):
    got = brain._parse(raw)
    assert (got[0] if got else None) == reply


def test_visitors_get_pages_they_can_open(app, client, data):
    assert [x["url"] for x in ask(client, "كيف أختبر مستواي؟")["links"]] == ["/level"]
    html = client.get("/companion/").get_data(as_text=True)
    assert "data-cmp-team" not in html and "data-cmp-visitor" in html
    assert client.post("/companion/team", json={"text": "hello there"}).status_code in (302, 401)


def test_page_works_without_javascript(app, client, data):
    client.get("/lang/ar")
    assert "cmp-launch" not in client.get("/companion/").get_data(as_text=True)
    assert "/programs/" in client.post("/companion/ask", data={"text": "where are the courses"}).get_data(as_text=True)
    assert client.post("/companion/ask", json={"text": ""}).status_code == 400
    assert client.post("/companion/ask", json={"text": 5}).status_code == 400
    login(client, "member@t.dev")
    html = client.post("/companion/ask", data={"text": "أين مقعدي القديم بالضبط؟"}).get_data(as_text=True)
    form = html[html.index("data-cmp-team"):]
    assert not form.split(">")[0].endswith("hidden") and "أين مقعدي القديم بالضبط؟</textarea>" in form


# ---------------------------------------------------------------- to the team and back
def test_question_reaches_the_team_and_the_answer_reaches_her(app, client, data):
    app.config.update(TELEGRAM_BOT_TOKEN="x", TELEGRAM_BOT_USERNAME="b")
    u = db.session.get(User, data["member"]); u.profile.telegram_chat_id = "777"; db.session.commit()
    login(client, "member@t.dev")
    assert client.post("/companion/team", json={"text": "كيف أنقل مقعدي؟ <b>", "page": "/programs/"}).get_json()["ok"]
    assert client.post("/companion/team", json={"text": "كيف أنقل مقعدي؟ <b>"}).get_json()["ok"]      # pressed twice
    q = SupportQuestion.query.one()
    assert q.status == "open" and q.page == "/programs/"
    assert Notification.query.filter_by(user_id=data["admin"], message_key="notif.support_new").count() == 1
    assert client.get("/admin/support").status_code == 403
    client.post("/auth/logout"); login(client, "admin@t.dev")
    assert "كيف أنقل مقعدي؟ &lt;b&gt;" in client.get("/admin/support").get_data(as_text=True)
    form = {"question_id": q.id, "action": "answer", "answer": "تواصلي معنا قبل بداية الدفعة.", "teach": "1"}
    client.post("/admin/support", data=form)
    assert db.session.get(SupportQuestion, q.id).status == "open"                       # teaching needs the general question
    with mock.patch.object(bot, "call", return_value={"ok": True}) as call:
        client.post("/admin/support", data={**form, "general": "كيف أنقل مقعدي إلى الدفعة القادمة؟"})
        client.post("/admin/support", data={**form, "general": "كيف أنقل مقعدي إلى الدفعة القادمة؟"})    # saved again: told once
    assert call.call_count == 1 and call.call_args[0][1]["chat_id"] == "777" and "&lt;b&gt;" in call.call_args[0][1]["text"]
    assert Notification.query.filter_by(user_id=data["member"], message_key="notif.support_answer").count() == 1
    client.post("/auth/logout"); login(client, "member@t.dev")
    assert "تواصلي معنا قبل بداية الدفعة." in client.get("/companion/").get_data(as_text=True)
    client.post("/auth/logout"); login(client, "member2@t.dev")
    assert "تواصلي معنا" not in client.get("/companion/").get_data(as_text=True)      # only her own questions
    assert ask(client, "عاوزة انقل مقعدي للدفعة القادمة")["reply"] == "تواصلي معنا قبل بداية الدفعة."   # Dalila learned it


def test_daily_limit(app, client, data):
    login(client, "member@t.dev")
    for i in range(5):
        assert client.post("/companion/team", json={"text": f"question {i}"}).status_code == 200
    r = client.post("/companion/team", json={"text": "question 6"})
    assert r.status_code == 400 and "5" in r.get_json()["message"] and SupportQuestion.query.count() == 5


# ---------------------------------------------------------------- Telegram
@pytest.fixture
def tg(app, client, data):
    app.config.update(TELEGRAM_BOT_TOKEN="x", TELEGRAM_BOT_USERNAME="b", TEAM_ALERTS_SYNC=True, SITE_URL="https://girls-castle.com")
    db.session.get(User, data["member"]).profile.telegram_chat_id = "777"
    db.session.commit()
    sent = []

    def post(update):
        with mock.patch.object(bot, "call", side_effect=lambda m, p, timeout=8: sent.append((m, p)) or {"ok": True}):
            assert client.post("/telegram/webhook", json=update,
                               headers={"X-Telegram-Bot-Api-Secret-Token": bot.webhook_secret()}).status_code == 200
        out = [p for m, p in sent if m == "sendMessage"]
        sent.clear()
        return out
    return post


def _msg(text, chat=777):
    return {"message": {"message_id": 9, "chat": {"id": chat, "type": "private"}, "text": text}}


def test_dalila_answers_on_telegram(tg, data):
    out = tg(_msg("كيف أربط المايك؟ الميكروفون لا يعمل"))
    assert len(out) == 1 and "جرّبي الميكروفون" in out[0]["text"] and out[0]["reply_parameters"]["message_id"] == 9
    rows = out[0]["reply_markup"]["inline_keyboard"]
    assert rows[0][0]["url"] == "https://girls-castle.com/practice/" and rows[-1][0]["callback_data"] == "sup:team"
    assert SupportQuestion.query.count() == 0
    out = tg({"callback_query": {"id": "1", "data": "sup:team", "message": {
        "chat": {"id": 777, "type": "private"}, "reply_to_message": {"text": "الميكروفون لا يعمل"}}}})
    assert "الفريق" in out[0]["text"] and SupportQuestion.query.one().source == "telegram"


def test_unknown_question_on_telegram_goes_to_the_team(tg, data):
    out = tg(_msg("متى يرجع لي المبلغ لو انسحبت؟"))
    assert "وصل سؤالكِ إلى الفريق" in out[0]["text"] and SupportQuestion.query.count() == 1


def test_answers_to_an_absence_message_still_reach_a_person(tg, data):
    db.session.add(AbsenceNudge(user_id=data["member"], anchor=utcnow().date(), step=3, sent_at=utcnow() - timedelta(hours=5)))
    db.session.commit()
    with mock.patch("app.telegram.helper.reply") as dalila:
        tg(_msg("هل أقدر أعوّض الجلسات؟"))
        tg(_msg("النت قاطع عندنا"))
    dalila.assert_not_called()
    with mock.patch("app.telegram.helper.reply") as dalila:
        tg(_msg("كيف أدخل الغرفة؟", chat=555))          # an account that is not linked
    dalila.assert_not_called()


def test_course_interest_stays_with_the_team(tg, data):
    with mock.patch("app.telegram.helper.reply") as dalila:
        tg(_msg("متى يبدأ الكورس الجديد؟"))
        tg(_msg("بكم دورة المحادثة؟"))
    dalila.assert_not_called()


def test_the_background_answer_has_what_it_needs(app, tg, data):
    """Live, the answer is sent from a thread that starts with nothing: no app, no request."""
    from threading import Thread

    from app.telegram import helper
    seen = []
    with mock.patch.object(helper, "_reply", side_effect=lambda pr, text, mid: seen.append(helper.t("support.to_team", "ar"))), \
            mock.patch.object(helper.db.session, "get") as get, mock.patch.object(helper.db.session, "remove"):
        get.return_value.telegram_chat_id = "777"
        app.config["TEAM_ALERTS_SYNC"] = False
        with mock.patch.object(helper.threading, "Thread", side_effect=lambda target, args, daemon: Thread(target=target, args=args)) as made:
            helper.reply(mock.Mock(id=1), "كيف؟")
            assert made.called
        import threading
        for th in threading.enumerate():
            if th is not threading.current_thread() and th.daemon is False:
                th.join(5)
    assert seen == ["أرسلي سؤالي للفريق"]
