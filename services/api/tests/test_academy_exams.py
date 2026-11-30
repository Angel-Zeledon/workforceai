"""Academy progress, exams, certificates (PDF + public verification) and migration."""

from __future__ import annotations

import json
import re
import sqlite3
from collections.abc import Generator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from _academy import (
    BASE,
    ORIGIN,
    auth,
    body_text,
    db_session,
    email_code,
    install_outbox,
    make_client,
    sign_up,
)
from fastapi.testclient import TestClient
from sqlalchemy import select, update

import pycaret_server

_SERVER_ROOT = Path(pycaret_server.__file__).resolve().parents[1]
COURSE = "foundations"


@pytest.fixture
def outbox(monkeypatch):
    return install_outbox(monkeypatch)


@pytest.fixture
def client(tmp_path, monkeypatch, outbox) -> Generator[TestClient]:
    yield from make_client(tmp_path, monkeypatch)


@pytest.fixture
def session(client, outbox) -> dict:
    return sign_up(client, outbox)


def _plan(attempt_id: str) -> list[dict]:
    from pycaret_server.db import AcademyExamAttempt

    with db_session() as db:
        return db.get(AcademyExamAttempt, attempt_id).plan


def _answers(attempt_id: str, right: int) -> dict[str, list[str]]:
    """Right answers for the first ``right`` questions, nothing for the rest."""
    from pycaret_server.academy import exams
    from pycaret_server.academy.catalog import get_course

    course = get_course(COURSE)
    out: dict[str, list[str]] = {}
    for n, item in enumerate(_plan(attempt_id), start=1):
        q = course.question(item["qid"])
        good = [
            exams.OPTION_IDS[pos]
            for pos, orig in enumerate(item["perm"])
            if q.options[orig].correct
        ]
        out[f"q{n}"] = good if n <= right else []
    return out


def _start(client, session, **body) -> TestClient:
    return client.post(f"{BASE}/me/exams/{COURSE}/attempts", json=body, headers=auth(session))


# ------------------------------------------------------------------ catalog + progress


def test_public_course_list(client) -> None:
    body = client.get(f"{BASE}/courses").json()
    (c,) = [c for c in body["courses"] if c["id"] == COURSE]
    assert c["exam"]["questions"] == 30 and c["exam"]["pass_score"] == 0.8
    assert len(c["modules"]) == 6
    assert "questions" not in json.dumps(c["modules"])


def test_progress_round_trip_and_validation(client, session) -> None:
    h = auth(session)
    url = f"{BASE}/me/progress/{COURSE}/data/profile-a-dataset"
    first = client.put(url, headers=h)
    assert first.status_code == 200 and first.json()["step"] == "data/profile-a-dataset"
    again = client.put(url, headers=h)
    assert again.json()["completed_at"] == first.json()["completed_at"]
    got = client.get(f"{BASE}/me/progress", params={"course": COURSE}, headers=h).json()
    assert got == {"courses": {COURSE: ["data/profile-a-dataset"]}}
    assert client.delete(url, headers=h).status_code == 204
    got = client.get(f"{BASE}/me/progress", params={"course": COURSE}, headers=h).json()
    assert got == {"courses": {COURSE: []}}
    assert client.put(f"{BASE}/me/progress/{COURSE}/data/ghost", headers=h).status_code == 404
    assert client.put(f"{BASE}/me/progress/nope/data/x", headers=h).status_code == 404
    assert client.put(url).status_code == 401


def test_write_limit_per_learner(tmp_path, monkeypatch, outbox) -> None:
    gen = make_client(tmp_path, monkeypatch, PYCARET_RATE_LIMIT_ACADEMY_WRITE="3")
    c = next(gen)
    s = sign_up(c, outbox)
    url = f"{BASE}/me/progress/{COURSE}/data/profile-a-dataset"
    codes = [c.put(url, headers=auth(s)).status_code for _ in range(4)]
    assert codes == [200, 200, 200, 429]
    gen.close()


# ------------------------------------------------------------------ exams


def test_exam_payload_never_contains_answers(client, session) -> None:
    r = _start(client, session)
    assert r.status_code == 201, r.text
    attempt = r.json()
    blob = json.dumps(attempt, ensure_ascii=False)
    for word in ('"correct"', '"kind"', '"module"', '"review"', '"perm"', '"plan"'):
        assert word not in blob
    from pycaret_server.academy.catalog import get_course

    for q in get_course(COURSE).questions:
        assert f'"{q.id}"' not in blob
    assert len(attempt["questions"]) == 30
    assert attempt["time_limit_minutes"] == 60
    # Reading it back (resume) is just as clean.
    again = client.get(f"{BASE}/me/exams/attempts/{attempt['id']}", headers=auth(session)).json()
    assert again["status"] == "open" and '"correct"' not in json.dumps(again)


def test_exam_in_spanish(client, session) -> None:
    r = client.post(
        f"{BASE}/me/exams/{COURSE}/attempts", json={"locale": "es"}, headers=auth(session)
    ).json()
    assert r["locale"] == "es"
    assert any(q["prompt"].startswith("¿") for q in r["questions"])


def test_open_attempt_is_resumed_not_redrawn(client, session) -> None:
    first = _start(client, session)
    second = _start(client, session)
    assert first.status_code == 201 and second.status_code == 200
    drop = lambda b: {k: v for k, v in b.items() if k != "server_now"}  # noqa: E731
    assert drop(first.json()) == drop(second.json())
    status = client.get(f"{BASE}/me/exams/{COURSE}", headers=auth(session)).json()
    assert status["open_attempt"]["id"] == first.json()["id"]


def test_failed_attempt_reports_areas_without_answers(client, session) -> None:
    attempt = _start(client, session).json()
    r = client.post(
        f"{BASE}/me/exams/attempts/{attempt['id']}/submit",
        json={"answers": _answers(attempt["id"], 15)},
        headers=auth(session),
    )
    assert r.status_code == 200, r.text
    res = r.json()
    assert res["correct"] == 15 and res["total"] == 30 and res["passed"] is False
    assert res["certificate"] is None
    assert res["review"]["steps"]
    blob = json.dumps(res)
    assert '"correct": true' not in blob and "q1" not in blob
    again = client.post(
        f"{BASE}/me/exams/attempts/{attempt['id']}/submit",
        json={"answers": {}},
        headers=auth(session),
    )
    assert again.status_code == 409


def test_pass_issues_one_certificate_and_blocks_more_attempts(client, session) -> None:
    attempt = _start(client, session).json()
    res = client.post(
        f"{BASE}/me/exams/attempts/{attempt['id']}/submit",
        json={"answers": _answers(attempt["id"], 24)},  # exactly 80 %
        headers=auth(session),
    ).json()
    assert res["passed"] is True and res["score"] == 0.8
    cert = res["certificate"]
    assert re.fullmatch(r"MLF-[0-9A-HJKMNP-TV-Z]{4}-[0-9A-HJKMNP-TV-Z]{4}", cert["code"])
    assert cert["name"] == "Ada Lovelace" and cert["course_title"]["en"].startswith("Mymlflow")
    blocked = _start(client, session)
    assert blocked.status_code == 409 and blocked.json()["detail"]["code"] == "already_certified"
    mine = client.get(f"{BASE}/me/certificates", headers=auth(session)).json()
    assert [c["code"] for c in mine["certificates"]] == [cert["code"]]
    status = client.get(f"{BASE}/me/exams/{COURSE}", headers=auth(session)).json()
    assert status["certificate"]["code"] == cert["code"] and status["last_result"]["passed"]


def test_one_attempt_per_window_then_429(client, session) -> None:
    a = _start(client, session).json()
    client.post(
        f"{BASE}/me/exams/attempts/{a['id']}/submit",
        json={"answers": {}},
        headers=auth(session),
    )
    r = _start(client, session)
    assert r.status_code == 429
    detail = r.json()["detail"]
    assert detail["code"] == "attempts_exhausted" and detail["next_attempt_at"]
    assert 0 < int(r.headers["retry-after"]) <= 24 * 3600
    status = client.get(f"{BASE}/me/exams/{COURSE}", headers=auth(session)).json()
    assert status["attempts_left"] == 0 and status["next_attempt_at"]

    # Once the wait is over, one attempt frees up.
    from pycaret_server.db import AcademyExamStart

    with db_session() as db:
        db.execute(
            update(AcademyExamStart).values(started_at=datetime.now(UTC) - timedelta(hours=25))
        )
        db.commit()
    assert _start(client, session).status_code == 201


def test_erasing_yourself_does_not_reset_the_wait(client, session, outbox) -> None:
    a = _start(client, session).json()
    client.post(
        f"{BASE}/me/exams/attempts/{a['id']}/submit", json={"answers": {}}, headers=auth(session)
    )
    assert client.delete(f"{BASE}/me", headers=auth(session)).status_code == 204
    again = sign_up(client, outbox)  # same address, fresh account
    r = _start(client, again)
    assert r.status_code == 429 and r.json()["detail"]["code"] == "attempts_exhausted"
    from pycaret_server.db import AcademyExamStart

    with db_session() as db:
        (row,) = db.scalars(select(AcademyExamStart)).all()
    assert "ada" not in row.email_hash and len(row.email_hash) == 64  # hashed, no address


def test_the_wait_is_per_email_not_per_account(client, session, outbox) -> None:
    _start(client, session)
    other = sign_up(client, outbox, name="Bob", email="bob@example.com")
    assert _start(client, other).status_code == 201


def test_racing_starts_reserve_one_exam(client, session) -> None:
    """The reservation row is unique per (email, course): a second reserve loses."""
    from sqlalchemy.exc import IntegrityError

    from pycaret_server.api.academy import _email_hash
    from pycaret_server.db import AcademyExamStart

    _start(client, session)
    with db_session() as db:
        db.add(
            AcademyExamStart(
                email_hash=_email_hash("ada@example.com"),
                course_id=COURSE,
                started_at=datetime.now(UTC),
            )
        )
        with pytest.raises(IntegrityError):
            db.flush()


def test_start_without_mail_transport_is_503(tmp_path, monkeypatch, outbox) -> None:
    gen = make_client(tmp_path, monkeypatch)
    c = next(gen)
    s = sign_up(c, outbox)
    from pycaret_server.config import get_settings

    monkeypatch.setattr(get_settings(), "smtp_host", None)
    r = c.post(f"{BASE}/me/exams/{COURSE}/attempts", json={}, headers=auth(s))
    assert r.status_code == 503 and r.json()["detail"]["code"] == "email_unavailable"
    gen.close()


def test_answers_are_saved_as_you_go_and_come_back(client, session) -> None:
    attempt = _start(client, session).json()
    assert attempt["answers"] == {} and attempt["server_now"]
    saved = client.put(
        f"{BASE}/me/exams/attempts/{attempt['id']}/answers",
        json={"answers": {"q1": ["a"]}},
        headers=auth(session),
    )
    assert saved.status_code == 200
    resumed = _start(client, session)
    assert resumed.status_code == 200 and resumed.json()["answers"] == {"q1": ["a"]}
    assert resumed.json()["id"] == attempt["id"]


def test_exam_needs_no_account_progress(client, session) -> None:
    """Modules are optional preparation: zero progress can still start and pass."""
    got = client.get(f"{BASE}/me/progress", params={"course": COURSE}, headers=auth(session))
    assert got.json()["courses"][COURSE] == []
    status = client.get(f"{BASE}/me/exams/{COURSE}", headers=auth(session)).json()
    assert status["attempts_left"] == 1 and status["next_attempt_at"] is None
    assert _start(client, session).status_code == 201


def test_a_brand_new_learner_certifies_without_opening_one_lesson(client, outbox) -> None:
    """The whole flow, as on StockAI: name and email, the 6-digit code, the exam,
    the certificate with its ID, the mail with the PDF and the public page."""
    ask = client.post(
        f"{BASE}/auth/code",
        json={"name": "Grace Hopper", "email": "grace@example.com", "locale": "es"},
    )
    assert ask.status_code == 202
    code = email_code(outbox[-1])
    wrong = "000000" if code != "000000" else "111111"
    enter = {"email": "grace@example.com"}
    bad = client.post(f"{BASE}/auth/verify", json={**enter, "code": wrong})
    assert bad.status_code == 400 and bad.json()["detail"]["code"] == "invalid_code"
    learner = client.post(f"{BASE}/auth/verify", json={**enter, "code": code}).json()

    attempt = _start(client, learner, locale="es").json()
    assert len(attempt["questions"]) == 30
    res = client.post(
        f"{BASE}/me/exams/attempts/{attempt['id']}/submit",
        json={"answers": _answers(attempt["id"], 24)},
        headers=auth(learner),
    ).json()
    assert res["passed"] is True and res["correct"] == 24
    cert = res["certificate"]
    assert re.fullmatch(r"MLF-[0-9A-Z]{4}-[0-9A-Z]{4}", cert["code"])
    # No step was ever marked as done.
    progress = client.get(f"{BASE}/me/progress", headers=auth(learner)).json()["courses"]
    assert not any(progress.values())

    public = client.get(f"{BASE}/certificates/{cert['code']}").json()
    assert public["name"] == "Grace Hopper" and public["email"] == "grace@example.com"
    assert public["status"] == "valid" and public["score"] == 0.8
    (mail,) = [m for m in outbox if m["Subject"] == "Tu certificado de usuario de Mymlflow"]
    text = body_text(mail)
    assert "¡Felicidades, Grace!" in text and "80 %" in text
    assert f"/capacitacion/certificado/{cert['code']}" in text


def _expire(attempt_id: str, seconds: int = 120) -> None:
    from pycaret_server.db import AcademyExamAttempt

    with db_session() as db:
        db.execute(
            update(AcademyExamAttempt)
            .where(AcademyExamAttempt.id == attempt_id)
            .values(expires_at=datetime.now(UTC) - timedelta(seconds=seconds))
        )
        db.commit()


def test_late_submit_is_410_and_grades_only_what_was_saved(client, session) -> None:
    attempt = _start(client, session).json()
    _expire(attempt["id"])
    r = client.post(
        f"{BASE}/me/exams/attempts/{attempt['id']}/submit",
        json={"answers": _answers(attempt["id"], 30)},  # too late: not taken
        headers=auth(session),
    )
    assert r.status_code == 410 and r.json()["detail"]["code"] == "attempt_expired"
    got = client.get(f"{BASE}/me/exams/attempts/{attempt['id']}", headers=auth(session)).json()
    assert got["status"] == "expired" and got["result"]["passed"] is False
    assert client.get(f"{BASE}/me/certificates", headers=auth(session)).json() == {
        "certificates": []
    }


def test_expired_exam_is_graded_with_the_saved_answers(client, session, outbox) -> None:
    """A closed tab ends in a result (here a pass), not a burnt attempt."""
    attempt = _start(client, session).json()
    client.put(
        f"{BASE}/me/exams/attempts/{attempt['id']}/answers",
        json={"answers": _answers(attempt["id"], 30)},
        headers=auth(session),
    )
    _expire(attempt["id"], 3600)
    status = client.get(f"{BASE}/me/exams/{COURSE}", headers=auth(session)).json()
    assert status["open_attempt"] is None and status["certificate"]["code"].startswith("MLF-")
    assert status["last_result"]["status"] == "expired" and status["last_result"]["passed"]
    assert any(
        m["To"] == "ada@example.com" and m.get_content_type() == "multipart/mixed" for m in outbox
    )


@pytest.mark.parametrize("path", ["status", "attempt", "start", "submit", "save", "late_submit"])
def test_expiry_mail_is_deferred_and_a_failing_mailer_breaks_nothing(
    client, session, monkeypatch, path
) -> None:
    """The expiry grade runs in the request; the mail is a background task."""
    from fastapi import BackgroundTasks

    from pycaret_server.api import academy

    attempt = _start(client, session).json()
    client.put(
        f"{BASE}/me/exams/attempts/{attempt['id']}/answers",
        json={"answers": _answers(attempt["id"], 30)},
        headers=auth(session),
    )
    if path != "submit":
        _expire(attempt["id"], 3600)
    from pycaret_server import mailer

    queued: list[object] = []
    real_add = BackgroundTasks.add_task

    def spy_add(self, func, *args, **kwargs):
        queued.append(func)
        return real_add(self, func, *args, **kwargs)

    def boom(msg):
        raise RuntimeError("smtp down")

    monkeypatch.setattr(BackgroundTasks, "add_task", spy_add)
    monkeypatch.setattr(mailer, "deliver", boom)
    h = auth(session)
    if path == "status":
        r = client.get(f"{BASE}/me/exams/{COURSE}", headers=h)
    elif path == "attempt":
        r = client.get(f"{BASE}/me/exams/attempts/{attempt['id']}", headers=h)
    elif path == "submit":
        r = client.post(
            f"{BASE}/me/exams/attempts/{attempt['id']}/submit",
            json={"answers": _answers(attempt["id"], 30)},
            headers=h,
        )
    elif path == "save":
        r = client.put(
            f"{BASE}/me/exams/attempts/{attempt['id']}/answers", json={"answers": {}}, headers=h
        )
    elif path == "late_submit":
        r = client.post(
            f"{BASE}/me/exams/attempts/{attempt['id']}/submit", json={"answers": {}}, headers=h
        )
    else:
        r = _start(client, session)  # the stale grade runs first: it is the pass
        assert r.status_code == 409 and r.json()["detail"]["code"] == "already_certified"
    assert r.status_code in (200, 409, 410), r.text
    if path in ("save", "late_submit"):
        assert r.json()["detail"]["code"] == "attempt_expired"
    assert (
        academy._mail_certificate in queued
    )  # handed to the background, not called inside the handler
    certs = client.get(f"{BASE}/me/certificates", headers=h).json()["certificates"]
    assert len(certs) == 1  # issued in the request, mail failure never revokes it


def test_abandoned_attempt_with_nothing_saved_fails_when_status_is_read(client, session) -> None:
    attempt = _start(client, session).json()
    _expire(attempt["id"], 3600)
    status = client.get(f"{BASE}/me/exams/{COURSE}", headers=auth(session)).json()
    assert status["open_attempt"] is None and status["attempts_left"] == 0
    assert status["last_result"]["status"] == "expired" and not status["last_result"]["passed"]
    assert _start(client, session).status_code == 429  # the attempt was spent


def test_someone_elses_attempt_is_404(client, session, outbox) -> None:
    attempt = _start(client, session).json()
    other = sign_up(client, outbox, name="Bob", email="bob@example.com")
    url = f"{BASE}/me/exams/attempts/{attempt['id']}"
    assert client.get(url, headers=auth(other)).status_code == 404
    assert (
        client.post(f"{url}/submit", json={"answers": {}}, headers=auth(other)).status_code == 404
    )


def test_submit_rejects_oversized_answers(client, session) -> None:
    attempt = _start(client, session).json()
    r = client.post(
        f"{BASE}/me/exams/attempts/{attempt['id']}/submit",
        json={"answers": {"q1": ["a"] * 50}},
        headers=auth(session),
    )
    assert r.status_code == 422


# ------------------------------------------------------------------ certificates


def _pass(client, session) -> dict:
    attempt = _start(client, session).json()
    return client.post(
        f"{BASE}/me/exams/attempts/{attempt['id']}/submit",
        json={"answers": _answers(attempt["id"], 30)},
        headers=auth(session),
    ).json()["certificate"]


def test_public_verification_shows_name_and_email(client, session) -> None:
    cert = _pass(client, session)
    r = client.get(f"{BASE}/certificates/{cert['code']}", headers={"Origin": ORIGIN})
    assert r.status_code == 200
    assert r.headers["access-control-allow-origin"] == ORIGIN
    body = r.json()
    assert body["status"] == "valid" and body["name"] == "Ada Lovelace"
    assert body["course_id"] == COURSE and body["issued_at"]
    assert body["email"] == "ada@example.com"
    assert "token" not in json.dumps(body)
    # Lower case and missing dashes still match.
    loose = cert["code"].lower().replace("-", "")
    assert client.get(f"{BASE}/certificates/{loose}").json()["code"] == cert["code"]
    assert client.get(f"{BASE}/certificates/MLF-0000-0000").status_code == 404
    assert client.get(f"{BASE}/certificates/MLF-0000-0000-0000").status_code == 404
    assert client.get(f"{BASE}/certificates/garbage").status_code == 404


def test_legacy_twelve_character_codes_still_resolve(client, session) -> None:
    cert = _pass(client, session)
    from pycaret_server.db import AcademyCertificate

    with db_session() as db:
        db.execute(update(AcademyCertificate).values(code="MLF-7K2Q-9XPD-3WBN"))
        db.commit()
    for form in ("MLF-7K2Q-9XPD-3WBN", "mlf7k2q9xpd3wbn", "MLF 7K2Q 9XPD 3WBN"):
        body = client.get(f"{BASE}/certificates/{form}").json()
        assert body["code"] == "MLF-7K2Q-9XPD-3WBN" and body["name"] == cert["name"]


def test_new_codes_are_unique_and_unambiguous() -> None:
    from pycaret_server.api.academy import _new_code, normalize_code

    codes = {_new_code() for _ in range(300)}
    assert len(codes) == 300
    assert all(re.fullmatch(r"MLF-[0-9A-HJKMNP-TV-Z]{4}-[0-9A-HJKMNP-TV-Z]{4}", c) for c in codes)
    assert all(normalize_code(c) == c for c in codes)


def test_revoked_certificate_says_so(client, session) -> None:
    cert = _pass(client, session)
    from pycaret_server.db import AcademyCertificate

    with db_session() as db:
        db.execute(update(AcademyCertificate).values(revoked_at=datetime.now(UTC)))
        db.commit()
    assert client.get(f"{BASE}/certificates/{cert['code']}").json()["status"] == "revoked"


def test_certificate_keeps_the_name_it_was_issued_with(client, session) -> None:
    cert = _pass(client, session)
    client.patch(f"{BASE}/me", json={"name": "Someone Else"}, headers=auth(session))
    assert client.get(f"{BASE}/certificates/{cert['code']}").json()["name"] == "Ada Lovelace"


def test_public_lookup_is_rate_limited(tmp_path, monkeypatch, outbox) -> None:
    gen = make_client(tmp_path, monkeypatch, PYCARET_RATE_LIMIT_ACADEMY_PUBLIC_IP="2")
    c = next(gen)
    codes = [c.get(f"{BASE}/certificates/MLF-0000-0000-0000").status_code for _ in range(3)]
    assert codes == [404, 404, 429]
    gen.close()


@pytest.mark.parametrize(
    "locale, words",
    [
        ("en", b"passed the Mymlflow user certification exam"),
        ("es", b"aprob\\363 el examen de certificaci\\363n de usuario de Mymlflow"),
    ],
)
def test_public_pdf_in_the_asked_language(client, session, locale, words) -> None:
    cert = _pass(client, session)
    r = client.get(f"{BASE}/certificates/{cert['code']}/pdf", params={"locale": locale})
    assert r.status_code == 200 and r.headers["content-type"] == "application/pdf"
    assert cert["code"] in r.headers["content-disposition"]
    pdf = r.content
    assert pdf.startswith(b"%PDF-1.4") and pdf.rstrip().endswith(b"%%EOF")
    assert words in pdf and cert["code"].encode() in pdf and b"Ada Lovelace" in pdf
    assert b"ada@example.com" in pdf and b"learning.mymlflow.com/" in pdf
    assert b"/S /URI /URI (https://learning.mymlflow.com/" in pdf  # the line is a link
    # The certificate is for the exam; it says nothing about finishing a course.
    assert b"complet" not in pdf and b"finaliza" not in pdf
    assert client.get(f"{BASE}/certificates/MLF-0000-0000/pdf").status_code == 404


def test_passing_emails_the_pdf_with_the_verification_link(client, session, outbox) -> None:
    attempt = _start(client, session, locale="es").json()
    res = client.post(
        f"{BASE}/me/exams/attempts/{attempt['id']}/submit",
        json={"answers": _answers(attempt["id"], 30)},
        headers=auth(session),
    ).json()
    code = res["certificate"]["code"]
    (msg,) = [m for m in outbox if "certificado" in m["Subject"].lower()]
    assert msg["To"] == "ada@example.com"
    (pdf,) = [a for a in msg.iter_attachments() if a.get_content_type() == "application/pdf"]
    assert pdf.get_filename() == f"mlflow-certificate-{code}.pdf"
    assert pdf.get_content().startswith(b"%PDF")
    text = body_text(msg)
    assert f"https://learning.mymlflow.com/capacitacion/certificado/{code}" in text and code in text


def test_a_failed_mail_never_takes_the_certificate_away(
    client, session, monkeypatch, caplog
) -> None:
    from pycaret_server import mailer

    def boom(msg):
        raise RuntimeError("smtp down")

    monkeypatch.setattr(mailer, "deliver", boom)
    cert = _pass(client, session)
    assert client.get(f"{BASE}/certificates/{cert['code']}").json()["status"] == "valid"
    assert client.get(f"{BASE}/me/certificates", headers=auth(session)).json()["certificates"]


def test_one_certificate_per_candidate_and_course(client, session) -> None:
    from pycaret_server.db import AcademyCertificate

    _pass(client, session)
    with db_session() as db:
        assert len(db.scalars(select(AcademyCertificate)).all()) == 1


def test_delete_me_removes_certificates(client, session) -> None:
    cert = _pass(client, session)
    assert client.delete(f"{BASE}/me", headers=auth(session)).status_code == 204
    assert client.get(f"{BASE}/certificates/{cert['code']}").status_code == 404


def test_pdf_writer_handles_unicode_and_long_names() -> None:
    from pycaret_server.academy.pdf import certificate_text, render_certificate_pdf, text_width

    t = certificate_text(
        locale="en",
        name="Zoë 李 " + "Bartholomew-Featherstonehaugh " * 4,
        course_title="Mymlflow Foundations",
        score=1.0,
        issued_at=datetime(2026, 11, 22, tzinfo=UTC),
        code="MLF-AAAA-BBBB",
        verify_url="https://learning.mymlflow.com/training/certificate/MLF-AAAA-BBBB",
    )
    pdf = render_certificate_pdf(t)
    assert pdf.startswith(b"%PDF") and b"Zo\\353 ?" in pdf  # ë in WinAnsi, CJK as '?'
    assert text_width("Hello", "F1", 10) > 0
    # Every byte outside the stream header is ASCII-safe text.
    assert b"\nstartxref\n" in pdf


# ------------------------------------------------------------------ migration


def test_migration_is_the_single_head_and_round_trips(tmp_path, monkeypatch) -> None:
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    from pycaret_server.db.bootstrap import _run_alembic

    cfg = Config(str(_SERVER_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(_SERVER_ROOT / "pycaret_server" / "migrations"))
    script = ScriptDirectory.from_config(cfg)
    assert len(script.get_heads()) == 1
    assert script.get_revision("e7c3b9a1d4f6").down_revision == "d1e5a7c93b24"

    db_file = tmp_path / "mig.db"
    url = f"sqlite:///{db_file}"
    monkeypatch.setenv("ALEMBIC_URL", url)
    _run_alembic("upgrade", "head", url=url)
    con = sqlite3.connect(db_file)
    tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    con.close()
    assert {
        "academy_learners",
        "academy_login_tokens",
        "academy_sessions",
        "academy_progress",
        "academy_exam_attempts",
        "academy_certificates",
        "academy_exam_starts",
    } <= tables
    _run_alembic("downgrade", "d1e5a7c93b24", url=url)
    con = sqlite3.connect(db_file)
    tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    con.close()
    assert "academy_exam_starts" not in tables and "academy_certificates" in tables
