"""The speaking-only placement test: what is asked, how it is scored, and what she gets back."""
import json
import pathlib
import random
from datetime import timedelta
from unittest import mock

from app.courses import summary_score
from app.extensions import db
from app.models import Enrollment, PlacementAttempt, User
from app.models.base import utcnow
from app.placement import analyse
from app.placement.bank import BANK, TASK_BY_ID, audio_name, draw_tasks
from app.placement.level import cefr_of
from app.placement.scoring import CRITERIA, cefr_for, feedback, match, score_test
from tests.conftest import login
from tests.placement_samples import SAMPLES, items_of
from tests.test_coach_voice import _service

SPOKE = '[{"id": "q1", "transcript": "I am a teacher and I like tea", "seconds": 20}]'
STATIC = pathlib.Path(__file__).resolve().parent.parent / "app/static"

# What women at each level might say; the timing includes the time they think.
A1 = [("question", "my name is Amal I am from Sudan I like tea", 30), ("picture", "woman food", 25), ("talk", "", 0)]
A2 = [("question", "I am a teacher and I live in Riyadh. I like cooking and reading. I have two sisters.", 35),
      ("picture", "I see a woman. She is sell food and there is many plate. She is wearing blue.", 40),
      ("talk", "I like study with my friends because it is fun and they help me", 30)]
B1 = [("question", "I usually wake up at six and I make breakfast for my children. Then I go to work because I am a nurse in a "
       "small hospital. After work I like to walk with my sister and we talk about our day.", 42),
      ("picture", "In this picture I can see a group of people who are sitting in the park. They have a picnic and the weather "
       "is nice. I think they are friends or maybe a family, and they look happy.", 42),
      ("talk", "In my opinion it is better to study with friends, because when I am alone I get bored. For example last year I "
       "studied for an exam with my friend and she explained the difficult parts, so I passed. But sometimes we talk too much.", 55)]
B2 = [(k, x + " Although it takes effort, I actually believe that small habits matter more than talent, which is something I "
       "discovered when I moved abroad and had to rebuild my whole routine from scratch within a few months.", s)
      for k, x, s in B1]


def _items(talks, repeats):
    """repeats: how many of the four sentences (easiest first) she said back."""
    lines = [t for t in BANK["repeat"] if t["id"].endswith("-1")]
    return ([{"type": k, "lv": "", "transcript": x, "seconds": s, "prompt": ""} for k, x, s in talks]
            + [{"type": "repeat", "lv": t["lv"], "transcript": t["prompt"] if n < repeats else "", "seconds": 8, "prompt": t["prompt"]}
               for n, t in enumerate(lines)])


def test_bank_is_complete_and_every_prompt_has_its_sound_and_picture():
    assert len(TASK_BY_ID) == sum(len(p) for p in BANK.values())
    for t in TASK_BY_ID.values():
        assert t["ar"] and t["en"] and t["max"] <= 60
        assert (STATIC / f"audio/placement/{audio_name(t)}.mp3").stat().st_size > 2000
        if t["type"] == "picture":
            assert (STATIC / f"images/placement/{t['img']}.webp").exists() and t["alt_ar"] and t["alt_en"]


def test_each_test_is_fresh_and_goes_from_easy_to_free_speech():
    rng = random.Random(4)
    a = draw_tasks(rng=rng)
    assert [t["type"] for t in a] == ["question", "picture"] + ["repeat"] * 4 + ["talk"]
    assert [t["lv"] for t in a[2:6]] == ["A1", "A2", "B1", "B2"]
    b = draw_tasks(avoid=[t["id"] for t in a], rng=rng)
    assert not {t["id"] for t in a} & {t["id"] for t in b}


def test_levels_follow_the_cefr_steps():
    got = [score_test(_items(*x))["cefr"] for x in ((A1, 1), (A2, 2), (B1, 3), (B2, 4))]
    assert got == ["A1", "A2", "B1", "B2"]
    top = score_test(_items(B2, 4), {"vocabulary": 5, "grammar": 5, "coherence": 5})
    assert top["cefr"] == "C1" and set(top["criteria"]) == set(CRITERIA)


def test_the_written_samples_get_their_level():
    parts = ("vocabulary", "grammar", "coherence")
    got = {s["name"]: score_test(items_of(s), dict(zip(parts, s["reader"])))["cefr"] for s in SAMPLES}
    assert got == {s["name"]: s["level"] for s in SAMPLES}


def test_fluent_talk_reaches_c1_but_speed_alone_does_not():
    s = next(x for x in SAMPLES if x["name"] == "C1 fluent, with grammar slips")
    parts = ("vocabulary", "grammar", "coherence")

    def level(sample, *bands):
        return score_test(items_of(sample), dict(zip(parts, bands)))["cefr"]
    assert level(s, 4, 3, 4) == "C1"                                     # slips in grammar do not hold her back
    assert level({**s, "repeats": 3}, 4, 3, 4) == "C1"                   # nor does one long sentence she could not repeat
    assert level(s, 3, 3, 3) == "B2" and level(s, 3, 2, 3) == "B1"       # the same speed, plainer or faulty words
    assert score_test(items_of(s))["cefr"] == "B2"                       # nobody has read her words yet


def test_an_earlier_result_keeps_its_level_until_the_team_decides(app, data):
    a = PlacementAttempt(user_id=data["member"], quiz_score=0, speaking_score=78, total=78, suggested_level="B2-C1",
                         details=json.dumps({"v": 2, "speech_recognised": True, "cefr": "B2"}))
    assert cefr_of(a) == "B2"
    a.confirmed_level = "B1-B2"                                          # the team chose another course level
    a.final_score = 78
    assert cefr_of(a) is None


def test_it_is_kind():
    full = score_test(_items(B1, 3))["total"]
    skipped = score_test([i for i in _items(B1, 3) if i["type"] != "picture"])["total"]
    assert abs(full - skipped) <= 6                                      # a skipped step does not pull her down
    assert match("she cook dinner and I washed the dishes", "She cooked dinner and I washed the dishes.") == 100   # one slip
    assert match("I've been learning English since I finished university", "I have been learning English since I finished university.") == 100
    assert match("the meeting Thursday", "She told me that the meeting was moved to Thursday.") < 50
    assert score_test(_items([("question", "hello yes", 5)], 0)) is None    # too little to judge: the trainer listens


def test_feedback_names_a_strength_and_at_most_two_things():
    s, weak = feedback({"fluency": 30, "vocabulary": 60, "grammar": 38, "coherence": 40, "repeat": 80})
    assert s == "repeat" and weak == ["fluency", "grammar"]
    assert feedback({"fluency": 30, "vocabulary": 60})[1] == ["fluency"]


def _send(client, talks=B1, **files):
    tasks = [{"id": i, "transcript": x, "seconds": s} for i, (_, x, s) in zip(("q1", "p1", "t1"), talks)]
    return client.post("/placement/submit", data={"tasks": json.dumps(tasks), **files}, content_type="multipart/form-data")


def test_the_page_has_no_written_questions(app, client, data):
    login(client, "member@t.dev")
    page = client.get("/placement/?lang=ar").get_data(as_text=True)
    assert "data-q-options" not in page and "audio/placement/" in page and "images/placement/" in page
    assert "Permissions" not in page


def test_result_without_ai_and_the_ai_reading(app, client, data):
    login(client, "member@t.dev")
    r = _send(client)
    a = PlacementAttempt.query.one()
    d = json.loads(a.details)
    assert r.json["ok"] and d["state"] == "done" and d["speech_recognised"] and a.quiz_score == 0
    assert "grammar" not in d["criteria"] and a.total == a.speaking_score > 0      # nobody has judged her grammar yet
    page = client.get(r.json["redirect"] + "?lang=en").get_data(as_text=True)
    assert "Work on this now" in page and f">{cefr_for(a.total)}</p>" in page
    assert client.get(f"/placement/status/{a.id}").json == {"done": True}
    # with the AI: its reading, and only corrections of what she really said
    a.user_id = data["trainer"]; db.session.commit()
    answer = {"english": True, "vocabulary": 3, "grammar": "4", "coherence": 9, "fixes": [
        {"said": "when I am alone I get bored", "better": "I get bored when I study alone", "en": "More natural.", "ar": "أكثر طبيعية."},
        {"said": "I never said these words at all", "better": "x y z", "en": "", "ar": ""}, "junk"]}
    sent = []
    with mock.patch.object(summary_score, "ai_ready", lambda: True), \
            mock.patch.object(summary_score, "_ask", lambda system, text, n, **_: sent.append(text) or answer):
        _send(client, [("question", "Hello my name is Sara Ali. " + B1[0][1], 42)] + B1[1:])
    d = json.loads(PlacementAttempt.query.order_by(PlacementAttempt.id.desc()).first().details)
    assert d["criteria"]["grammar"] == 70 and d["reader"] == {"vocabulary": 3, "grammar": 4, "coherence": 5}
    assert [f["said"] for f in d["fixes"]] == ["when I am alone I get bored"]
    assert "Sara" not in sent[0]                                                    # her name is not sent


def test_our_own_service_hears_her_and_beats_the_browser_text(app, client, data):
    import io
    login(client, "member@t.dev")
    with _service(app, calls=(calls := [])):
        _send(client, [("question", "", 20)], audio_0=(io.BytesIO(b"sound"), "task0.webm"))
    d = json.loads(PlacementAttempt.query.one().details)
    assert ("/stt", b"sound") in calls and d["tasks"][0]["transcript"] == "I like tea."
    assert not d["speech_recognised"]                      # three words are not enough for a level


def test_no_text_means_no_level_and_a_retake_at_once(app, client, data):
    import io
    login(client, "member@t.dev")
    r = _send(client, [("question", "", 20)], audio_0=(io.BytesIO(b"sound"), "task0.webm"))
    a = PlacementAttempt.query.one()
    assert not a.level_known
    page = client.get(r.json["redirect"] + "?lang=en").get_data(as_text=True)
    assert "could not estimate your level" in page and "trainer will" not in page and 'id="plan"' not in page
    test = client.get("/placement/").get_data(as_text=True)              # nobody reviews it by hand: no 30 days to wait
    assert "Take the test again now" in test and 'data-start disabled' not in test
    assert client.get("/my-castle/").status_code == 200
    db.session.add(Enrollment(user_id=data["member"], batch_id=data["batch"], status="active")); db.session.commit()     # her trainer
    client.post("/auth/logout"); login(client, "trainer@t.dev")
    client.post(f"/admin/placements/{a.id}/confirm", data={"fluency": 3, "pronunciation": 3, "grammar": 3, "vocabulary": 3, "level": "auto"})
    db.session.expire_all()
    assert a.final_score == 60 and a.confirmed_level == "B1-B2" and a.level_known


def test_an_empty_test_is_refused_and_not_counted(app, client, data):
    login(client, "member@t.dev")
    for tasks in ("[]", '[{"id": "q1"}]'):
        assert client.post("/placement/submit", data={"tasks": tasks}).status_code == 422
    for tasks in ("{}", '[{"id": "nope"}]', '[{"id": "q1"}, {"id": "q1"}]', '["x"]', "no json"):
        assert client.post("/placement/submit", data={"tasks": tasks}).status_code in (400, 429)
    assert PlacementAttempt.query.count() == 0


def test_a_hearing_stopped_by_a_restart_starts_again(app, client, data):
    login(client, "member@t.dev")
    _send(client)
    a = PlacementAttempt.query.one()
    d = json.loads(a.details)
    d.update(state="working", speech_recognised=False, since=utcnow().isoformat())
    a.details = json.dumps(d); db.session.commit()
    page = client.get(f"/placement/result/{a.id}?lang=en").get_data(as_text=True)
    assert "We are listening" in page and client.get(f"/placement/status/{a.id}").json == {"done": False}
    d["since"] = (utcnow() - analyse.STALE - timedelta(minutes=1)).isoformat()
    a.details = json.dumps(d); db.session.commit()
    assert client.get(f"/placement/status/{a.id}").json == {"done": True}
    db.session.expire_all()
    assert a.level_known


def test_the_trainers_decision_is_never_overwritten(app, client, data):
    login(client, "member@t.dev")
    with mock.patch.object(analyse, "kick"):
        _send(client)
    a = PlacementAttempt.query.one()
    a.status, a.confirmed_level, a.suggested_level = "confirmed", "A1-A2", "A1-A2"; db.session.commit()
    analyse.kick(a.id)
    db.session.expire_all()
    assert a.confirmed_level == a.suggested_level == "A1-A2" and a.total == 0 and json.loads(a.details)["state"] == "done"


def test_results_from_the_old_test_still_open(app, client, data):
    db.session.add(Enrollment(user_id=data["member"], batch_id=data["batch"], status="active")); db.session.commit()     # her trainer
    a = PlacementAttempt(user_id=data["member"], quiz_score=80, speaking_score=50, total=65, suggested_level="B1-B2",
                         details=json.dumps({"correct": 9, "n": 12, "speech_recognised": True, "tasks": [
                             {"task": 0, "prompt": "Introduce yourself.", "transcript": "Hi", "words": 1, "wpm": 5, "score": 50}]}))
    db.session.add(a); db.session.commit()
    login(client, "member@t.dev")
    page = client.get(f"/placement/result/{a.id}?lang=en").get_data(as_text=True)
    assert "80%" in page and "Introduce yourself." in page and 'id="plan"' in page
    client.post("/auth/logout"); login(client, "trainer@t.dev")
    assert 'data-wq="30"' in client.get("/admin/placements").get_data(as_text=True)


def test_recordings_survive_in_database_and_play_with_range(app, client, data, tmp_path):
    import io, os, shutil
    login(client, "member@t.dev")
    client.get("/placement/")
    audio = b"OggS" + os.urandom(5000)
    r = client.post("/placement/submit", data={"tasks": json.dumps([{"id": i} for i in ("q1", "p1", "t1")]),
                                               "audio_0": (io.BytesIO(audio), "task0.webm"),
                                               "audio_2": (io.BytesIO(b"x" * 10), "task2.exe")},
                    content_type="multipart/form-data")
    a = PlacementAttempt.query.one()
    assert a.audio_list() == ["db:0", "", ""]
    # the server's upload folder is wiped (as on a restart): the recording still plays
    shutil.rmtree(app.config["UPLOAD_FOLDER"], ignore_errors=True)
    full = client.get(f"/placement/audio/{a.id}/0")
    assert full.status_code == 200 and full.data == audio and full.mimetype == "audio/webm"
    part = client.get(f"/placement/audio/{a.id}/0", headers={"Range": "bytes=0-99"})
    assert part.status_code == 206 and len(part.data) == 100                       # what Safari/iPhone needs
    assert "attachment" in client.get(f"/placement/audio/{a.id}/0?dl=1").headers["Content-Disposition"]
    assert client.get(f"/placement/audio/{a.id}/2").status_code == 404
    # another member can't listen
    client.post("/auth/logout"); login(client, "member2@t.dev")
    assert client.get(f"/placement/audio/{a.id}/0").status_code == 403
