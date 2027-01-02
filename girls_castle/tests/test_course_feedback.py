"""End-of-course survey and testimonials: who may send, what shows when, who may read, consent, numbers, reports."""
import io
import re
from datetime import date, timedelta

import pytest
from flask import current_app
from sqlalchemy.exc import IntegrityError
from werkzeug.datastructures import MultiDict

from app.extensions import db
from app.feedback import reviews, service, stats
from app.feedback.questions import EVERY, PARTS, WEEK, QUESTIONS, check, final, from_rows, read
from app.models import (Batch, CourseFeedback, CourseFeedbackAnswer, CourseModule, CourseReview, CourseReviewLog, Enrollment,
                        Lesson, LessonProgress, Notification, User, UserAvatar)
from tests.conftest import login, make


def survey(**over):
    form = {"experience": "first", "goal": "confidence", "before": "4", "after": "8", "gains": ["longer", "mic"],
            "best": "المكالمات", "hard": ["tech"], "help": "fast", "change": "وقت أطول", "needs": ["community", "level2"], "nps": "9",
            **{f"parts.{p}": "5" for p in PARTS}}
    form.update(over)
    return {k: v for k, v in form.items() if v is not None}


REVIEW = {"body": "تجربة جميلة غيّرت كلامي بالإنجليزي", "benefit": "اللايف", "recommend": "yes", "name_mode": "first",
          "places": ["course", "home"], "rating": "5", "show_rating": "1", "consent": "1"}


@pytest.fixture
def ended(data):
    """The member holds a confirmed seat in a batch that ended yesterday (the course has no lessons here)."""
    b = db.session.get(Batch, data["batch"])
    b.start_date, b.end_date = date.today() - timedelta(days=43), date.today() - timedelta(days=1)
    db.session.add(Enrollment(user_id=data["member"], batch_id=b.id, status="active"))
    db.session.commit()
    data["url"] = f"/my-castle/course-feedback/{b.id}"
    data["review"] = f"/my-castle/course-review/{b.id}"
    return data


def keys(user_id):
    return [n.message_key for n in Notification.query.filter_by(user_id=user_id).order_by(Notification.id)]


def as_(client, email):
    client.get("/auth/logout")
    client.post("/auth/logout")
    login(client, email)
    return client


def send(client, data, **over):
    return client.post(data["url"], data=survey(**over))


# ------------------------------------------------------------------ 1, 2: who may send it
def test_student_who_finished_sends_it_once(client, ended):
    login(client, "member@t.dev")
    assert f'href="{ended["url"]}"' in client.get("/my-castle/").text
    page = client.get(ended["url"]).text
    assert "Speaking Course" in page and "Batch 1" in page
    assert send(client, ended).status_code == 302
    row = CourseFeedback.query.one()
    assert row.status == "submitted" and row.draft is None and row.submitted_at
    d = from_rows(row.answers)
    assert d["before"] == 4 and d["after"] == 8 and d["nps"] == 9 and d["needs"] == ["community", "level2"] and d["parts"]["live"] == 5
    assert keys(ended["member"])[-1] == "notif.cfb_received"
    assert "notif.cfb_new" in keys(ended["trainer"])
    # a second one is refused
    assert send(client, ended, before="1").status_code == 302
    assert CourseFeedback.query.count() == 1 and from_rows(CourseFeedback.query.one().answers)["before"] == 4
    assert f'href="{ended["url"]}"' not in client.get("/my-castle/").text
    assert client.post(ended["url"] + "/draft", data=survey()).status_code == 409


def test_student_who_did_not_finish_is_refused_until_an_exception(client, ended):
    b = db.session.get(Batch, ended["batch"])
    b.end_date = date.today() + timedelta(days=9)
    db.session.commit()
    login(client, "member@t.dev")
    assert client.get(ended["url"]).status_code == 403
    assert send(client, ended).status_code == 403
    assert client.post(ended["url"] + "/draft", data=survey()).status_code == 409
    assert CourseFeedback.query.count() == 0
    grant = f"/admin/course-feedback/batches/{b.id}/exception"
    form = {"user_id": ended["member"], "kind": "early", "reason": "سافرت قبل النهاية"}
    assert client.post(grant, data=form).status_code == 403                                # not by herself
    assert as_(client, "trainer@t.dev").post(grant, data=form).status_code == 403           # nor by the trainer
    as_(client, "admin@t.dev").post(grant, data={**form, "reason": ""})                     # nor without a reason
    assert not service.eligible_ids(b)
    client.post(grant, data=form)
    assert "سافرت قبل النهاية" in client.get(f"/admin/course-feedback/answers?batch={b.id}").text
    assert send(as_(client, "member@t.dev"), ended).status_code == 302
    assert CourseFeedback.query.one().status == "submitted"


def test_finished_means_enough_lessons_done(app, ended):
    b = db.session.get(Batch, ended["batch"])
    m = CourseModule(program_id=b.program_id, title_en="W", title_ar="W", position=1)
    m.lessons = [Lesson(kind="task", title_en=str(i), title_ar=str(i), position=i) for i in range(4)]
    db.session.add(m)
    db.session.commit()
    assert not service.finished_ids(b)
    db.session.add(LessonProgress(user_id=ended["member"], lesson_id=m.lessons[0].id, status="completed"))
    db.session.commit()
    assert not service.finished_ids(b)                       # 25%
    db.session.add(LessonProgress(user_id=ended["member"], lesson_id=m.lessons[1].id, status="completed"))
    db.session.commit()
    assert service.finished_ids(b) == {ended["member"]}      # 50%, the default
    stats.save_settings({"min_done": "80"})
    db.session.commit()
    assert not service.finished_ids(b)
    Enrollment.query.update({"status": "completed"})         # the team marked her seat as completed
    db.session.commit()
    db.session.expire_all()
    assert service.finished_ids(b) == {ended["member"]}


def test_other_members_visitors_and_unpaid_seats_never_get_in(client, ended):
    assert client.get(ended["url"]).status_code == 302
    login(client, "member2@t.dev")
    for url in (ended["url"], ended["url"] + "/thanks", ended["review"]):
        assert client.get(url).status_code == 404
    assert send(client, ended).status_code == 404
    db.session.add(Enrollment(user_id=ended["member2"], batch_id=ended["batch"], status="pending"))
    db.session.commit()
    assert client.get(ended["url"]).status_code == 404


def test_again_exception_allows_exactly_one_more_and_the_newest_counts(client, ended):
    login(client, "member@t.dev")
    send(client, ended)
    grant = f"/admin/course-feedback/batches/{ended['batch']}/exception"
    form = {"user_id": ended["member"], "kind": "again", "reason": "طلبت التعديل"}
    as_(client, "admin@t.dev").post(grant, data=form)
    client.post(grant, data=form)          # pressed twice: still one
    as_(client, "member@t.dev")
    send(client, ended, after="10")
    send(client, ended, after="1")
    assert [r.attempt for r in CourseFeedback.query.order_by(CourseFeedback.attempt)] == [1, 2]
    (row,) = service.responses([ended["batch"]])
    assert from_rows(row.answers)["after"] == 10


# ------------------------------------------------------------------ 3-12: the form's rules
@pytest.mark.parametrize("choice", ["first", "again", "elsewhere"])
def test_each_experience_is_its_own_answer(client, ended, choice):
    login(client, "member@t.dev")
    page = client.get(ended["url"]).text
    assert f'name="experience" value="{choice}"' in page
    send(client, ended, experience=choice)
    assert CourseFeedbackAnswer.query.filter_by(question="experience").one().option == choice


def errors(**over):
    return check(read(MultiDict(survey(**over))))


def test_rules_between_choices():
    assert errors() == {}
    assert set(errors(hard=["other"])) == {"hard_other"}                       # other difficulty: say which
    assert errors(hard=["other"], hard_other="الكهرباء") == {}
    assert errors(hard=["tech", "none"]) == {"hard": "cfb.err_alone"}
    assert errors(needs=["alone", "live"]) == {"needs": "cfb.err_alone"}
    assert errors(gains=["none", "mic"]) == {"gains": "cfb.err_alone"}
    assert errors(needs=["community", "level2", "live"]) == {}
    assert errors(help="no") == {} and errors(help="late", help_text="") == {}  # encouraged, never forced
    assert errors(best=None, more=None) == {}
    assert set(errors(change="  ", nps=None)) == {"change", "nps"}
    assert set(errors(**{"parts.live": None})) == {"parts"}
    for bad in ("0", "11", "x", "5.5"):
        assert "before" in errors(before=bad)
    assert "nps" not in errors(nps="0") and "nps" in errors(nps="11") and "nps" in errors(nps="-1")
    assert "experience" in errors(experience="hacked")


def test_text_of_a_hidden_question_is_not_stored():
    d = final(read(MultiDict(survey(hard=["time"], hard_other="قديم", help="fast", help_text="قديم", goal_other="قديم"))))
    assert not {"hard_other", "help_text", "goal_other"} & set(d)
    d = final(read(MultiDict(survey(help="late", help_text="اتأخر الرد"))))
    assert d["help_text"] == "اتأخر الرد"


def test_page_marks_conditional_questions(client, ended):
    login(client, "member@t.dev")
    page = client.get(ended["url"]).text
    assert re.search(r'id="q-help_text" data-q data-when="help" data-values="late no"', page)
    assert re.search(r'id="q-hard_other" data-q data-required data-when="hard" data-values="other"', page)
    assert page.count("data-alone") == 3


def test_mistake_keeps_every_answer_and_says_what_is_missing(client, ended):
    login(client, "member@t.dev")
    r = send(client, ended, change="", best="أنا كتبت كلام طويل")
    assert r.status_code == 400
    assert "أنا كتبت كلام طويل" in r.text and 'data-start="hard"' in r.text and 'id="q-change" data-q data-required' in r.text
    assert CourseFeedback.query.one().status == "draft"
    assert "أنا كتبت كلام طويل" in client.get(ended["url"]).text       # also after she comes back


def test_draft_is_private_to_her(client, ended):
    login(client, "member@t.dev")
    assert client.post(ended["url"] + "/draft", data={"best": "مسودة سرية", "before": "3"}).json["ok"]
    row = CourseFeedback.query.one()
    assert 'value="3" checked' in client.get(ended["url"]).text
    as_(client, "admin@t.dev")
    assert client.get(f"/admin/course-feedback/answers/{row.id}").status_code == 404
    assert "مسودة سرية" not in client.get("/admin/course-feedback").text


# ------------------------------------------------------------------ 13-17: testimonials
def test_survey_alone_creates_no_testimonial(client, ended):
    login(client, "member@t.dev")
    send(client, ended, best="جملة سرية")
    thanks = client.get(ended["url"] + "/thanks").text
    assert 'name="share" value="no" checked' in thanks
    assert client.get(ended["url"] + "/thanks?share=no").location.endswith("/my-castle/")
    assert CourseReview.query.count() == 0
    client.post("/auth/logout")
    for url in ("/", "/programs/speaking-course", "/programs/"):
        assert "جملة سرية" not in client.get(url).text


def test_testimonial_needs_its_own_consent_and_an_admin(client, ended):
    login(client, "member@t.dev")
    assert client.get(ended["review"]).location.endswith(ended["url"])      # the survey comes first
    send(client, ended)
    r = client.post(ended["review"], data={**REVIEW, "consent": ""})
    assert r.status_code == 400 and CourseReview.query.count() == 0
    assert 'name="consent" value="1">' in r.text                            # never ticked for her
    assert client.post(ended["review"], data={**REVIEW, "places": []}).status_code == 400
    assert client.post(ended["review"], data={**REVIEW, "name_mode": "alias"}).status_code == 400
    client.post(ended["review"], data=REVIEW)
    rev = CourseReview.query.one()
    assert rev.status == "pending" and rev.consent_at and "أوافق" in rev.consent_text or "voluntarily" in rev.consent_text
    assert "notif.crv_waiting" in keys(ended["admin"]) and "notif.crv_sent" in keys(ended["member"])
    client.post("/auth/logout")
    assert REVIEW["body"] not in client.get("/").text + client.get("/programs/speaking-course").text
    # only an admin decides
    url = f"/admin/course-reviews/{rev.id}/approve"
    assert as_(client, "trainer@t.dev").post(url).status_code == 403
    assert REVIEW["body"] in client.get("/admin/course-reviews").text       # she sees its state, without the buttons
    assert url not in client.get("/admin/course-reviews").text
    as_(client, "admin@t.dev").post(url)
    assert "notif.crv_approved" in keys(ended["member"])
    client.post("/auth/logout")
    for page in (client.get("/").text, client.get("/programs/speaking-course").text):
        assert REVIEW["body"] in page and "Sara" in page and "Sara Member" not in page
    assert REVIEW["body"] not in client.get("/programs/debate-club").text   # another course
    # consent taken back: gone at once, and it cannot be approved again
    as_(client, "member@t.dev").post(ended["review"] + "/withdraw")
    client.post("/auth/logout")
    assert REVIEW["body"] not in client.get("/").text + client.get("/programs/speaking-course").text
    as_(client, "admin@t.dev").post(url)
    assert db.session.get(CourseReview, rev.id).status == "hidden"


def approved(data, **over):
    client_form = MultiDict({**REVIEW, **over})
    user, batch = db.session.get(User, data["member"]), db.session.get(Batch, data["batch"])
    with current_app.test_request_context():
        values, errs = reviews.read(client_form, user)
        assert not errs
        r = reviews.send(user, batch, values)
        reviews.decide(r, "approve", db.session.get(User, data["admin"]))
        db.session.commit()
    return r


def test_hidden_rejected_archived_and_places(client, ended):
    r = approved(ended, places="course")
    assert [x.id for x in reviews.public("course")] == [r.id] and reviews.public("home") == []
    for action in ("hide", "reject", "archive"):
        as_(client, "admin@t.dev").post(f"/admin/course-reviews/{r.id}/{action}")
        assert reviews.public("course") == []


def test_database_refuses_an_approved_row_without_consent(app, ended):
    db.session.add(CourseReview(user_id=ended["member"], batch_id=ended["batch"], program_id=ended["program"], body="x", status="approved",
                                places="home", name_mode="none"))
    with pytest.raises(IntegrityError):
        db.session.commit()
    db.session.rollback()


def test_cannot_approve_someone_who_is_not_a_student(app, ended):
    r = approved(ended)
    reviews.decide(r, "hide", db.session.get(User, ended["admin"]))
    Enrollment.query.delete()
    db.session.commit()
    db.session.expire_all()
    with pytest.raises(reviews.Refused):
        reviews.decide(r, "approve", db.session.get(User, ended["admin"]))


def test_excerpt_edit_is_recorded_and_a_new_text_goes_back_to_review(client, ended):
    r = approved(ended)
    url = f"/admin/course-reviews/{r.id}/excerpt"
    as_(client, "admin@t.dev").post(url, data={"excerpt": "تجربة جميلة", "note": ""})
    assert db.session.get(CourseReview, r.id).excerpt is None                # no reason, no edit
    client.post(url, data={"excerpt": "تجربة جميلة", "note": "اختصار"})
    log = CourseReviewLog.query.filter_by(action="edited").one()
    assert (log.before, log.after, log.note, log.actor_id) == (REVIEW["body"], "تجربة جميلة", "اختصار", ended["admin"])
    assert r.body == REVIEW["body"] and reviews.public("home")[0].public_text == "تجربة جميلة"
    send(as_(client, "member@t.dev"), ended)
    client.post(ended["review"], data={**REVIEW, "body": "نص جديد كتبته أنا بنفسي"})
    assert r.status == "pending" and r.excerpt is None and reviews.public("home") == []


def test_names_and_photo_follow_her_choice(client, ended):
    user = db.session.get(User, ended["member"])
    user.profile.avatar = "photo:v1"
    db.session.add(UserAvatar(user_id=user.id, data=b"pic", mime="image/webp"))
    db.session.commit()
    r = approved(ended, name_mode="none", use_photo="1")
    photo = f"/course-voice/{r.id}/photo"
    page = client.get("/").text
    assert "Sara" not in page and photo not in page and client.get(photo).status_code == 404
    r = approved(ended, name_mode="alias", alias="نجمة")
    assert r.public_name == "نجمة" and not r.public_photo
    r = approved(ended, use_photo="1")
    assert client.get(photo).data == b"pic"
    user.profile.avatar = "photo:v2"                # a new photo she never agreed to publish
    db.session.commit()
    assert client.get(photo).status_code == 404


# ------------------------------------------------------------------ 18, 19: who may read the answers
def test_trainer_reads_only_her_own_batches(client, ended):
    login(client, "member@t.dev")
    send(client, ended, change="كلام سري للمدربة")
    row = CourseFeedback.query.one()
    pages = [f"/admin/course-feedback?batch={ended['batch']}", f"/admin/course-feedback/answers?batch={ended['batch']}",
             f"/admin/course-feedback/answers/{row.id}"]
    for url in pages + ["/admin/course-feedback", "/admin/course-reviews", "/admin/course-feedback/report.xlsx"]:
        assert client.get(url).status_code == 403                                              # the student herself
    as_(client, "trainer@t.dev")
    assert all(client.get(u).status_code == 200 for u in pages)
    assert "كلام سري للمدربة" in client.get("/admin/course-feedback").text
    assert client.get("/admin/course-feedback/report.pdf").status_code == 403
    assert client.post("/admin/course-feedback/settings", data={"min_done": "0"}).status_code == 403
    as_(client, "trainer2@t.dev")
    for url in pages + [f"/admin/course-reviews?batch={ended['batch']}"]:
        assert client.get(url).status_code == 403
    for url in ("/admin/course-feedback", "/admin/course-feedback/answers?q=كلام", f"/admin/course-feedback?program={ended['program']}"):
        page = client.get(url)
        assert page.status_code == 200 and "كلام سري للمدربة" not in page.text and "Sara" not in page.text
    client.post("/auth/logout")
    assert all(client.get(u).status_code == 302 for u in pages)


def test_admin_finds_and_filters(client, ended):
    login(client, "member@t.dev")
    send(client, ended, help="no", help_text="الصوت مقطوع", nps="3")
    as_(client, "admin@t.dev")
    base = "/admin/course-feedback/answers"
    assert "Sara Member" in client.get(base + "?q=الصوت").text and "Sara Member" not in client.get(base + "?q=zzz").text
    assert "Sara Member" in client.get(base + "?only=unsolved").text and "Sara Member" in client.get(base + "?only=unhappy").text
    assert client.get("/admin/course-feedback").status_code == 200


# ------------------------------------------------------------------ 20: numbers, alerts, reports
def answers(**over):
    return final(read(MultiDict(survey(**over))))


def test_numbers():
    rows = [answers(before="2", after="8", nps="10"), answers(before="5", after="6", nps="9", **{"parts.live": "2"}),
            answers(before="7", after="7", nps="7", hard=["tech", "time"]), answers(before="6", after="5", nps="6", hard=["none"], help="late")]
    s = stats.summarise(rows, 5)
    assert (s["n"], s["eligible"], s["rate"]) == (4, 5, 80)
    assert (s["before"], s["after"], s["change"], s["pairs"]) == (5.0, 6.5, 1.5, 4)
    assert (s["improved"], s["same"], s["less"]) == (2, 1, 1)
    assert s["nps"] == {"n": 4, "promoters": 2, "passives": 1, "detractors": 1, "score": 25}
    parts = {p["key"]: p["avg"] for p in s["parts"]}
    assert parts["live"] == 4.25 and parts["group"] == 5
    hard = {h["key"]: (h["n"], h["pct"]) for h in s["hard"]}
    assert hard["tech"] == (3, 75) and hard["time"] == (1, 25) and s["hard"][0]["key"] == "tech"
    assert s["unsolved"] == 1
    assert stats.nps([0, 6])["score"] == -100 and stats.nps([])["score"] is None
    empty = stats.summarise([], 0)
    assert empty["rate"] is None and empty["change"] is None and stats.alerts(empty, {k: v[0] for k, v in stats.SETTINGS.items()}) == []


def test_alerts_follow_the_limits_and_name_their_base():
    cfg = {k: v[0] for k, v in stats.SETTINGS.items()}
    bad = answers(hard=["tech"], nps="2", **{"parts.live": "1"})
    assert stats.alerts(stats.summarise([bad] * 2, 2), cfg) == []                    # too few answers to judge
    out = {a["code"]: a for a in stats.alerts(stats.summarise([bad] * 3, 3), cfg)}
    assert set(out) == {"part:live", "problem:tech", "unhappy"} and all(a["n"] == 3 for a in out.values())
    assert stats.alerts(stats.summarise([bad] * 3, 3), {**cfg, "min_answers": 4}) == []
    shy = answers(hard=["shy"])                                                       # not something the team repairs
    assert stats.alerts(stats.summarise([shy] * 3, 3), cfg) == []


def test_alert_is_told_once_and_new_answers_are_one_unread_line(client, ended):
    b = db.session.get(Batch, ended["batch"])
    for i in range(3):
        make(f"s{i}@t.dev", "member", f"Student {i}")
    db.session.flush()
    for i in range(3):
        db.session.add(Enrollment(user_id=User.query.filter_by(email=f"s{i}@t.dev").one().id, batch_id=b.id, status="active"))
    db.session.commit()
    for i in range(3):
        send(as_(client, f"s{i}@t.dev"), ended, help="no")
    assert CourseFeedback.query.filter_by(status="submitted").count() == 3
    assert keys(ended["trainer"]).count("notif.cfb_new") == 1
    assert keys(ended["admin"]).count("notif.cfb_alert") == 1 and keys(ended["trainer"]).count("notif.cfb_alert") == 1


def test_invitation_goes_out_once_to_those_who_finished(app, ended, monkeypatch):
    monkeypatch.setattr("app.telegram.task_nudges.WAKING", (0, 24))
    db.session.add(Enrollment(user_id=ended["member2"], batch_id=ended["batch"], status="pending"))
    db.session.commit()
    with app.test_request_context():
        assert service.invite_finished() == 1 and service.invite_finished() == 0
    assert keys(ended["member"]).count("notif.cfb_invite") == 1 and "notif.cfb_invite" not in keys(ended["member2"])
    Notification.query.delete()
    db.session.get(Batch, ended["batch"]).end_date = date.today() - timedelta(days=20)
    db.session.commit()
    with app.test_request_context():
        assert service.invite_finished() == 0            # an old batch is left in peace


def test_reports_hold_totals_only(client, ended):
    from openpyxl import load_workbook
    login(client, "member@t.dev")
    send(client, ended, change="كلام سري")
    as_(client, "admin@t.dev")

    def cells():
        wb = load_workbook(io.BytesIO(client.get("/admin/course-feedback/report.xlsx").data))
        return [c for ws in wb for row in ws.iter_rows(values_only=True) for c in row if c is not None], wb
    values, wb = cells()
    assert len(wb.sheetnames) == 2 and 4 not in values and 9 not in values            # one answer only: nothing to read from it
    client.post("/admin/course-feedback/settings", data={"min_answers": "1"})
    values, wb = cells()
    assert len(wb.sheetnames) == 9 and 4 in values
    assert not any("Sara" in str(v) or "كلام سري" in str(v) for v in values)
    pdf = client.get("/admin/course-feedback/report.pdf")
    assert pdf.data.startswith(b"%PDF") and pdf.mimetype == "application/pdf"
    assert client.get("/admin/course-feedback/report.csv").status_code == 404


def test_every_text_exists_in_both_languages():
    import json
    import pathlib
    root = pathlib.Path(__file__).resolve().parent.parent / "app" / "translations"
    ar, en = (json.loads((root / f"{x}.json").read_text("utf-8")) for x in ("ar", "en"))
    need = [f"cfb.q.{k}" for k in EVERY] + [f"cfb.o.{k}.{o}" for k, q in EVERY.items() for o in q.get("options", ())]
    assert not [k for k in need if k not in ar or k not in en]
    assert {k for k in ar if k.startswith(("cfb.", "crv."))} == {k for k in en if k.startswith(("cfb.", "crv."))}


def test_programme_with_surveys_can_still_be_deleted(app, ended):
    """A withdrawn seat leaves her survey behind; deleting the programme must take it along."""
    from app.admin.program_routes import delete_program
    user, b = db.session.get(User, ended["member"]), db.session.get(Batch, ended["batch"])
    with app.test_request_context():
        service.submit(user, b, answers())
    approved(ended)
    with app.test_request_context():
        delete_program(b.program)
        db.session.commit()
    assert not CourseFeedback.query.count() and not CourseFeedbackAnswer.query.count() and not CourseReview.query.count()


# ------------------------------------------------------------------ the short survey about the platform, for a running batch
def week(**over):
    form = {"w_device": "android", "w_trouble": ["sound"], "w_trouble_text": "المايك وقف", "w_start": "4", "w_now": "8", "w_online": "habit",
            "w_late": ["net", "time"], "w_helped": "fast", "w_change": "زر أوضح للمهمة", "w_contact": "no", **{f"w_ease.{p}": "4" for p in WEEK["w_ease"]["options"]}}
    return {k: v for k, v in {**form, **over}.items() if v is not None}


def test_week_survey_about_the_platform_is_apart_from_the_end_one(app, client, ended, monkeypatch):
    monkeypatch.setattr("app.telegram.task_nudges.WAKING", (0, 24))
    b = db.session.get(Batch, ended["batch"])
    b.end_date = date.today() + timedelta(days=30)
    db.session.add(Enrollment(user_id=ended["member2"], batch_id=b.id, status="pending"))       # not confirmed: left out
    db.session.commit()
    url, form, mine = f"/admin/course-feedback/batches/{b.id}/open", {"reason": "الأسبوع الثاني"}, f"/my-castle/platform-survey/{b.id}"
    as_(client, "member@t.dev")
    assert client.get(mine).status_code == 404 and client.post(url, data=form).status_code == 403
    assert as_(client, "trainer@t.dev").post(url, data=form).status_code == 403
    as_(client, "admin@t.dev").post(url, data={"reason": ""})
    assert service.week_missing(b) == {ended["member"]}
    assert url in client.get(f"/admin/course-feedback/platform?batch={b.id}").text
    client.post(url, data=form)
    client.post(url, data=form)                                                                # twice changes nothing
    assert len(service._grants(b, "week")) == 1 and not service.week_missing(b)
    with app.test_request_context():
        assert service.invite_finished() == 1 and service.invite_finished() == 0
    assert "notif.cfb_week" in keys(ended["member"]) and "notif.cfb_invite" not in keys(ended["member"])
    assert as_(client, "member2@t.dev").get(mine).status_code == 404
    as_(client, "member@t.dev")
    assert f'hm-survey" href="{mine}"' in client.get("/my-castle/").text and client.get(ended["url"]).status_code == 403     # the end one stays closed
    page = client.get(mine).text
    assert set(re.findall(r'data-q[^>]*', page)) and not re.search(r'id="q-(?!w_)', page)
    assert client.post(mine + "/draft", data=week(w_like="كل شي")).status_code == 200 and "كل شي" in client.get(mine).text
    assert client.post(mine, data=week(**{"w_ease.rooms": None})).status_code == 400
    assert client.post(mine, data=week(w_trouble=["sound", "none"])).status_code == 400
    r = client.post(mine, data=week(w_contact="yes", **{"w_ease.rooms": "0", "w_ease.tasks": "2"}))
    assert r.status_code == 302 and client.get(r.location).status_code == 200
    client.post(mine, data=week())
    assert CourseFeedback.query.filter_by(form="week", status="submitted").count() == 1 and f'hm-survey" href="{mine}"' not in client.get("/my-castle/").text
    assert client.post(ended["review"], data=REVIEW).status_code == 302                         # her own testimonial, if she likes
    assert client.get("/admin/course-feedback/platform").status_code == 403
    # results: her trainer and the admins, apart from the end-of-course numbers
    assert "notif.cfb_week_help" in keys(ended["admin"]) and "notif.cfb_week_new" in keys(ended["trainer"])
    assert not service.responses([b.id])
    s = stats.summarise_week([from_rows(x.answers) for x in service.responses([b.id], "week")], 1)
    ease = {p["key"]: p for p in s["ease"]}
    assert ease["rooms"]["avg"] is None and ease["rooms"]["untried"] == 1 and s["ease"][0]["key"] == "tasks" and s["change"] == 4
    one = f"/admin/course-feedback/answers/{CourseFeedback.query.filter_by(form='week').one().id}"
    text = as_(client, "trainer@t.dev").get(f"/admin/course-feedback/platform?batch={b.id}").text
    assert "Sara Member" in text and "زر أوضح للمهمة" in text and client.get(one).status_code == 200
    as_(client, "trainer2@t.dev")
    assert client.get(f"/admin/course-feedback/platform?batch={b.id}").status_code == 403 and client.get(one).status_code == 403
    assert "Sara Member" not in client.get("/admin/course-feedback/platform").text
    # the course ends: the full survey is asked for as always, and it alone makes the results
    b.end_date = date.today() - timedelta(days=1)
    db.session.commit()
    with app.test_request_context():
        assert service.invite_finished() == 1
    assert send(as_(client, "member@t.dev"), ended).status_code == 302
    assert len(service.responses([b.id])) == 1 and len(service.responses([b.id], "week")) == 1


def test_approved_ones_show_to_members_and_on_the_card_of_a_course_with_an_open_batch(client, ended):
    b = db.session.get(Batch, ended["batch"])
    b.status = "completed"
    r = approved(ended)
    as_(client, "member2@t.dev")
    assert REVIEW["body"] in client.get("/my-castle/").text
    assert "cvo-quote" not in client.get("/programs/").text                                     # no batch to join yet
    db.session.add(Batch(program=b.program, name="Batch 2", start_date=date.today() + timedelta(days=5),
                         end_date=date.today() + timedelta(days=45), capacity=9, status="open", instructor=b.instructor))
    db.session.commit()
    assert "cvo-quote" in client.get("/programs/").text
    home = client.get("/my-castle/").text
    assert home.index("hm-voices") < home.index("hm-cols")                                      # as soon as she comes in
    r.recommend = False                                                                         # only those who recommend it
    db.session.commit()
    assert REVIEW["body"] not in client.get("/my-castle/").text
    r.recommend = True
    r.status = "pending"
    db.session.commit()
    assert REVIEW["body"] not in client.get("/my-castle/").text + client.get("/programs/").text
