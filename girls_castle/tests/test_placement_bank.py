"""Varied placement questions: a fresh mix every attempt, several question types, scored only on the server."""
import json
import random
from collections import Counter

from app.extensions import db
from app.models import PlacementAttempt
from app.placement.bank import BANK, BY_ID, FORM, TASK_BANK, draw_form, score_served, client_questions
from tests.conftest import login


def test_bank_is_well_formed():
    assert len(BY_ID) == len(BANK)                                   # unique ids
    for q in BANK:
        assert 0 <= q["a"] < len(q["o"]) and len(set(q["o"])) == len(q["o"]) and q["ex_ar"] and q["ex_en"]
        if q["type"] == "read":
            assert q.get("ctx")
        if q["type"] == "listen":
            assert q.get("say") and q["say"] not in q["q"]
    per_level = Counter(q["lv"] for q in BANK)
    for lv, n in FORM:
        assert per_level[lv] >= n * 2                                # enough to change between attempts
    assert {q["type"] for q in BANK} == {"gap", "vocab", "reply", "read", "listen", "correct"}
    assert all(len(pool) >= 3 for pool in TASK_BANK.values())


def test_each_form_mixes_levels_and_types_and_avoids_last_one():
    rng = random.Random(7)
    a = draw_form(rng=rng)
    assert len(a) == sum(n for _, n in FORM)
    assert Counter(BY_ID[q]["lv"] for q, _ in a) == Counter(dict(FORM))
    assert len({BY_ID[q]["type"] for q, _ in a}) >= 4
    b = draw_form(avoid=[q for q, _ in a], rng=rng)
    overlap = {q for q, _ in a} & {q for q, _ in b}
    assert len(overlap) <= 1


def test_shuffled_options_are_scored_correctly():
    served = draw_form(rng=random.Random(3))
    shown = client_questions(served)
    right = [item["a"] for item in shown]
    assert score_served(served, right)[0] == 100
    assert score_served(served, [99] * len(served))[0] == 0          # nonsense indexes score nothing


def test_retake_gets_different_questions(app, client, data):
    login(client, "member@t.dev")
    page = client.get("/placement/").get_data(as_text=True)
    with client.session_transaction() as sess:
        first = sess["pl_form"]
    assert all(f'"id": "{q}"' in page or q in page for q, _ in first["q"][:3])
    client.post("/placement/submit", data={"answers": "[]", "tasks": "[]"})
    a = PlacementAttempt.query.one()
    d = json.loads(a.details)
    assert d["n"] == 12 and d["qids"] == [q for q, _ in first["q"]]
    assert d["tasks"][0]["prompt"]
    # staff can retake at once (members wait 30 days); new form avoids the previous questions
    a.user_id = data["trainer"]; db.session.commit()
    client.post("/auth/logout"); login(client, "trainer@t.dev")
    client.get("/placement/")
    with client.session_transaction() as sess:
        second = sess["pl_form"]
    assert len({q for q, _ in first["q"]} & {q for q, _ in second["q"]}) <= 1


def test_recordings_survive_in_database_and_play_with_range(app, client, data, tmp_path):
    import io, os, shutil
    login(client, "member@t.dev")
    client.get("/placement/")
    audio = b"OggS" + os.urandom(5000)
    r = client.post("/placement/submit", data={"answers": "[]", "tasks": "[]",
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
