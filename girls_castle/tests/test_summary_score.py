"""The automatic first mark for weekly summaries (app/courses/summary_score.py): it counts only what she really said,
stays a suggestion until the trainer marks, and sends out nothing but her nameless words."""
import json
from datetime import datetime, timedelta
from unittest import mock

import pytest

from app.coach import engine, voice
from app.courses import summary_score as ss
from app.courses.recording import purge_old
from app.extensions import db
from app.models import Batch, Lesson, LessonProgress, SiteSetting, SummaryGuide, SummaryReview, User
from app.models.base import utcnow
from tests.conftest import login
from tests.test_voice import Fresh
from tests.test_week_plan import SAT, _audio, _fill_week, _setup

IDEAS = ["Sleep helps the brain keep memories.", "Phones before bed make sleep worse.",
         "Adults need seven to nine hours.", "A fixed bedtime is the best habit."]
SAID = ("Hello my name is Sara Member and this video is about sleep. The man says that sleeping helps our brain to remember "
        "things. Also he says when we use the phone at night we sleep bad. I think it is good video and I like it.")
ANSWER = {"english": True, "ideas": [
    {"n": 1, "v": "full", "quote": "sleeping helps our brain to remember things"},
    {"n": 2, "v": "part", "quote": "when we use the phone at night we sleep badly"},     # the model tidied her grammar
    {"n": 3, "v": "full", "quote": "adults need between seven and nine hours"},          # she never said this
    {"n": 4, "v": "none", "quote": ""}]}


def _as(app, email):
    c = Fresh(app.test_client()); login(c, email)
    return c


@pytest.fixture
def world(app, data, tmp_path):
    """A sent summary, a fake voice service and a fake model. w["calls"] holds everything that left the site."""
    p, _ = _setup(app, data, tmp_path)
    app.config.update(COACH_VOICE_URL="http://voice.test", CLOUDFLARE_ACCOUNT_ID="a", CLOUDFLARE_AI_TOKEN="t")
    voice._health.update(at=-1e9, url=None)
    w = {"calls": [], "said": SAID, "answer": ANSWER, "stt": 0, "program": p.id}
    _fill_week(_as(app, "trainer@t.dev"), p)
    ls = Lesson.query.filter_by(slot="presentation").one()
    ls.publish_at = utcnow() - timedelta(hours=1)
    db.session.commit()
    w["lesson"] = ls.id

    def service(path, body=None, kind="", timeout=0):
        if path == "/health":
            return b'{"ok": true}'
        assert path == "/stt-long"
        w["stt"] += 1
        if w["said"] is None:
            raise voice.VoiceError("busy")
        return json.dumps({"text": w["said"], "seconds": 60}).encode()

    def model(system, messages, key, max_tokens=0, timeout=0):
        w["calls"].append(system + messages[0]["content"])
        if isinstance(w["answer"], Exception):
            raise w["answer"]
        return "Here it is:\n```json\n" + json.dumps(w["answer"]) + "\n```"
    with mock.patch.object(voice, "_call", service), mock.patch.object(engine, "call_cloudflare", model):
        yield w


def _approve(app, w, ideas=IDEAS, **extra):
    return _as(app, "trainer@t.dev").post(f"/admin/lessons/{w['lesson']}/summary", data={
        "action": "approve", "ideas": "\n".join(ideas), "source": "0:05\nSleep is good", **extra})


def _send(app, w):
    r = _as(app, "member@t.dev").post(f"/courses/lesson/{w['lesson']}/record", data={"audio": _audio(), "seconds": 60},
                                      content_type="multipart/form-data")
    assert r.json["ok"], r.json


def _review():
    db.session.expire_all()
    return SummaryReview.query.one()


def _mode(m):
    ss.save_mode(m); db.session.commit()


def test_text_helpers():
    assert ss.clean_source("0:00\nHello there\n1:02:03 my friends\n2 minutes, 3 seconds\n0:07 7 seconds and more") == \
        "Hello there my friends and more"
    assert ss.clean_source("WEBVTT\n\n1\n00:00:01.000 --> 00:00:03.000\nHi") == "Hi"
    assert ss.clean_source("[00:12] I slept 5 minutes, then left") == "I slept 5 minutes, then left"
    assert ss.clean_ideas("1. One\n- Two\n\n* Two\n3 apples") == ["One", "Two", "3 apples"]
    assert ss.without_name("Hi, my name is Sara Ali and I'm happy. I'm Sara.") == "Hi, my name is [name] and I'm happy. I'm [name]."
    assert ss.find_quote("helps our brain to remember", SAID) == "helps our brain to remember"
    assert ss.find_quote("adults need nine hours", SAID) is None and ss.find_quote("sleep", SAID) is None
    video = " ".join(f"word{i}" for i in range(80))
    assert ss.is_copied(video, video) and not ss.is_copied(SAID, video)
    item = lambda *vs: [{"v": v} for v in vs]
    assert ss.score_of(item("full", "part", "none", "check")) == 50
    assert ss.score_of(item("full", "check", "check")) is None


def test_scores_only_what_she_said_and_hides_her_name(app, data, world):
    _approve(app, world); _send(app, world)
    assert ss.run() == 1
    r = _review()
    assert (r.state, r.score, r.copied) == ("done", 50, False)       # full + half + none; idea 3 had no true quote
    assert [i["v"] for i in r.items()] == ["full", "part", "check", "none"]
    assert r.items()[1]["quote"] == "when we use the phone at night we sleep bad"
    assert r.items()[1]["quote"] in SAID                             # her own words, not the model's version
    assert "Sara" not in world["calls"][0] and "Member" not in world["calls"][0]
    assert ss.run() == 0 and world["stt"] == 1                       # nothing is done twice


def test_trial_trainer_confirms_and_student_sees_nothing_yet(app, data, world):
    _approve(app, world); _send(app, world); ss.run()
    m, tr = _as(app, "member@t.dev"), _as(app, "trainer@t.dev")
    page = m.get(f"/courses/lesson/{world['lesson']}").get_data(as_text=True)
    assert "ssc-card" not in page and "/privacy" in page
    prog = LessonProgress.query.filter_by(lesson_id=world["lesson"]).one()
    assert prog.teacher_score is None                                # a suggestion never becomes the mark by itself
    url = f"/admin/programs/{world['program']}/grading"
    html = tr.get(url).get_data(as_text=True)
    assert 'required value="50"' in html and IDEAS[2] in html
    _mode("all")
    page = m.get(f"/courses/lesson/{world['lesson']}").get_data(as_text=True)
    assert "50/100" in page and IDEAS[0] in page and IDEAS[3] not in page     # missing ideas are counted, not told
    tr.post(url, data={"progress_id": prog.id, "score": 65, "feedback": ""})
    db.session.expire_all()
    assert db.session.get(LessonProgress, prog.id).teacher_score == 65 and _review().score == 50
    assert "50/100" not in m.get(f"/courses/lesson/{world['lesson']}").get_data(as_text=True)
    assert ss.agreement()["n"] == 1 and ss.agreement()["lean"] == 15 and ss.agreement()["close_pct"] == 0
    a = _as(app, "admin@t.dev")
    assert "+15" in a.get("/admin/summary-score").get_data(as_text=True)
    a.post("/admin/summary-score", data={"mode": "nonsense"}); assert ss.mode() == "all"
    a.post("/admin/summary-score", data={"mode": "off"}); assert ss.mode() == "off"
    assert _as(app, "trainer@t.dev").get("/admin/summary-score").status_code in (302, 403)


def test_new_recording_and_new_ideas_are_scored_again(app, data, world):
    _approve(app, world); _send(app, world); ss.run()
    _approve(app, world, IDEAS[:3]); ss.run()
    assert _review().guide_version == 2 and world["stt"] == 1        # her words are kept, only the check runs again
    _approve(app, world, IDEAS[:3]); assert ss.run() == 0            # saved without a change
    m = _as(app, "member@t.dev")
    m.post(f"/courses/lesson/{world['lesson']}/record/delete")
    assert SummaryReview.query.count() == 0                          # her words go with her recording
    world["said"] = "Hello."
    _send(app, world); ss.run()
    r = _review()
    assert (r.state, r.reason, r.score) == ("listen", "unclear", None) and world["stt"] == 2
    tr = _as(app, "trainer@t.dev").get(f"/admin/programs/{world['program']}/grading").get_data(as_text=True)
    assert 'required value=""' in tr


def test_language_and_too_little_evidence_go_to_the_trainer(app, data, world):
    with app.test_request_context():
        world["answer"] = {"english": False, "ideas": []}
        assert ss.assess(SAID, 60, IDEAS, "")["reason"] == "language"
        world["answer"] = {"ideas": "all good, 100/100"}
        out = ss.assess(SAID, 60, IDEAS, "")
        assert (out["state"], out["reason"], out["score"]) == ("listen", "evidence", None)


def test_services_down_wait_and_give_up(app, data, world):
    _approve(app, world); _send(app, world)
    app.config["CLOUDFLARE_AI_TOKEN"] = None
    assert ss.run() == 0 and _review().tries == 0                    # not set up yet: it just waits
    app.config["CLOUDFLARE_AI_TOKEN"] = "t"
    world["answer"] = RuntimeError('Cloudflare AI error (HTTP 429): {"code":3036}')
    ss.run()
    r = _review()
    assert r.state == "waiting" and r.tries == 0 and r.next_try_at.date() == (utcnow() + timedelta(days=1)).date()
    world["answer"] = RuntimeError("HTTP 500")
    for n in range(1, ss.MAX_TRIES + 1):
        SummaryReview.query.update({"next_try_at": datetime(2020, 1, 1)}); db.session.commit()
        ss.run()
        assert _review().tries == n
    assert _review().state == "failed" and world["stt"] == 1
    assert _as(app, "trainer@t.dev").get(f"/admin/programs/{world['program']}/grading").status_code == 200


def test_two_workers_never_take_the_same_one(app, data, world):
    _approve(app, world); _send(app, world); ss.enqueue()
    now = utcnow()
    assert ss._claim(now) and ss._claim(now) is None
    assert ss._claim(now + timedelta(minutes=ss.CLAIM_MINUTES + 1))   # the first one died


def test_deleted_while_being_scored(app, data, world):
    _approve(app, world); _send(app, world); ss.enqueue()
    rid, at = ss._claim()
    real = ss.assess

    def slow(*a):
        out = real(*a)
        _as(app, "member@t.dev").post(f"/courses/lesson/{world['lesson']}/record/delete")
        return out
    with mock.patch.object(ss, "assess", slow):
        ss._process(rid, at)
    assert SummaryReview.query.count() == 0


def test_off_and_no_ideas_send_nothing(app, data, world):
    _send(app, world)
    assert ss.run() == 0 and SummaryReview.query.count() == 0        # no approved ideas
    _approve(app, world); _mode("off")
    assert ss.run() == 0 and SummaryReview.query.count() == 0 and world["calls"] == []


def test_guide_page_rules(app, data, world):
    url = f"/admin/lessons/{world['lesson']}/summary"
    tr = _as(app, "trainer@t.dev")
    assert tr.get(url).status_code == 200
    assert _as(app, "trainer2@t.dev").get(url).status_code == 403
    assert _as(app, "member@t.dev").get(url).status_code in (302, 403)
    other = Lesson.query.filter_by(slot="challenge").first().id
    assert tr.get(f"/admin/lessons/{other}/summary").status_code == 404
    world["answer"] = {"ideas": IDEAS}
    html = tr.post(url, data={"action": "suggest", "source": "0:01\nSleep is good", "ideas": ""}).get_data(as_text=True)
    g = SummaryGuide.query.one()
    assert IDEAS[0] in html and g.source == "Sleep is good" and not g.approved and not g.ideas     # she approves first
    world["answer"] = RuntimeError("down")
    assert tr.post(url, data={"action": "suggest", "source": "Kept text", "ideas": ""}).status_code == 200
    db.session.expire_all(); assert SummaryGuide.query.one().source == "Kept text"
    _approve(app, world, ["Only one"]); db.session.expire_all(); assert not SummaryGuide.query.one().approved
    _approve(app, world); db.session.expire_all(); assert SummaryGuide.query.one().approved
    assert f"/admin/lessons/{world['lesson']}/summary" in tr.get(f"/admin/programs/{world['program']}/weeks?week=1").get_data(as_text=True)
    tr.post(url, data={"action": "stop"}); db.session.expire_all(); assert not SummaryGuide.query.one().approved


def test_her_words_are_deleted_with_the_old_recording(app, data, world):
    _approve(app, world); _send(app, world); ss.run()
    b = db.session.get(Batch, data["batch"])
    assert purge_old(b.end_date + timedelta(days=31)) == 1
    r = _review()
    assert r.transcript is None and r.result is None and r.score == 50


# ------------------------------------------------ follow-up page: course > batch > week > state
def test_follow_up_is_a_tab_per_course(app, data, world):
    tr, url = _as(app, "trainer@t.dev"), f"/admin/programs/{world['program']}/summaries"
    assert tr.get("/admin/summaries").headers["Location"].endswith(url)
    html = tr.get(url).get_data(as_text=True)
    assert "Speaking Course" in html and "Debate Club" not in html        # only courses with summaries, and hers
    assert "<td>Sara Member</td>" in html and "Mona Member" not in html
    _approve(app, world); _send(app, world); ss.run()
    prog = LessonProgress.query.filter_by(lesson_id=world["lesson"]).one()
    link = f"/admin/programs/{world['program']}/grading?lesson={world['lesson']}"
    html = tr.get(url + "?show=mark").get_data(as_text=True)
    assert f"{link}#p{prog.id}" in html and "<td>50</td>" in html
    assert "<td>Sara Member</td>" not in tr.get(url + "?show=missing").get_data(as_text=True)
    r = tr.post(link, data={"progress_id": prog.id, "score": 70})
    assert r.headers["Location"].endswith(link)                       # back to the same week's list
    assert "<strong>70</strong>" in tr.get(url + "?show=marked").get_data(as_text=True)
    assert "Sara Member" in tr.get(link).get_data(as_text=True)
    assert tr.get(url + "?batch=999&show=x").status_code == 200
    assert _as(app, "trainer2@t.dev").get(url).status_code == 403
    assert _as(app, "trainer2@t.dev").get("/admin/summaries").status_code == 200       # no summaries: a note
    assert _as(app, "member@t.dev").get(url).status_code in (302, 403)
    a = _as(app, "admin@t.dev").get("/admin/summary-score").get_data(as_text=True)
    assert url in a and "+20" in a


def test_marking_page_groups_by_task(app, data, world):
    _send(app, world)
    other = Lesson.query.filter_by(slot="challenge").first()
    other.review_mode, other.publish_at = "teacher", utcnow() - timedelta(hours=1)
    db.session.add(LessonProgress(user_id=data["member"], lesson_id=other.id, status="completed", submission="My answer",
                                  completed_at=utcnow()))
    db.session.commit()
    tr, url = _as(app, "trainer@t.dev"), f"/admin/programs/{world['program']}/grading"
    assert "My answer" in tr.get(url).get_data(as_text=True)
    assert "My answer" not in tr.get(f"{url}?lesson={world['lesson']}").get_data(as_text=True)
    assert "My answer" in tr.get(f"{url}?lesson=99999").get_data(as_text=True)          # unknown task: everything
