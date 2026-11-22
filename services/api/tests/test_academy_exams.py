"""Academy progress, exams, certificates (PDF + public verification) and migration."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Generator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from _academy import BASE, ORIGIN, auth, db_session, install_outbox, make_client, sign_up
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


def _start(client, session) -> TestClient:
    return client.post(f"{BASE}/me/exams/{COURSE}/attempts", json={}, headers=auth(session))


# ------------------------------------------------------------------ catalog + progress


def test_public_course_list(client) -> None:
    body = client.get(f"{BASE}/courses").json()
    (c,) = [c for c in body["courses"] if c["id"] == COURSE]
    assert c["exam"]["questions"] == 20 and c["exam"]["pass_score"] == 0.8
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
    assert len(attempt["questions"]) == 20
    assert attempt["time_limit_minutes"] == 40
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
    assert first.json() == second.json()
    status = client.get(f"{BASE}/me/exams/{COURSE}", headers=auth(session)).json()
    assert status["attempts_used"] == 1 and status["open_attempt"]["id"] == first.json()["id"]


def test_failed_attempt_reports_areas_without_answers(client, session) -> None:
    attempt = _start(client, session).json()
    r = client.post(
        f"{BASE}/me/exams/attempts/{attempt['id']}/submit",
        json={"answers": _answers(attempt["id"], 15)},
        headers=auth(session),
    )
    assert r.status_code == 200, r.text
    res = r.json()
    assert res["correct"] == 15 and res["total"] == 20 and res["passed"] is False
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
        json={"answers": _answers(attempt["id"], 16)},  # exactly 80 %
        headers=auth(session),
    ).json()
    assert res["passed"] is True and res["score"] == 0.8
    cert = res["certificate"]
    assert cert["code"].startswith("MLF-") and len(cert["code"]) == 18
    assert cert["name"] == "Ada Lovelace" and cert["course_title"]["en"].startswith("Mlflow")
    blocked = _start(client, session)
    assert blocked.status_code == 409 and blocked.json()["detail"]["code"] == "already_certified"
    mine = client.get(f"{BASE}/me/certificates", headers=auth(session)).json()
    assert [c["code"] for c in mine["certificates"]] == [cert["code"]]
    status = client.get(f"{BASE}/me/exams/{COURSE}", headers=auth(session)).json()
    assert status["certificate"]["code"] == cert["code"] and status["last_result"]["passed"]


def test_three_attempts_per_window_then_429(client, session) -> None:
    for _ in range(3):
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

    # Once the oldest attempt leaves the 24 h window, one attempt frees up.
    from pycaret_server.db import AcademyExamAttempt

    with db_session() as db:
        oldest = db.scalars(
            select(AcademyExamAttempt).order_by(AcademyExamAttempt.started_at)
        ).first()
        oldest.started_at = datetime.now(UTC) - timedelta(hours=25)
        db.commit()
    assert _start(client, session).status_code == 201


def test_late_submit_is_410_and_counts_as_failed(client, session) -> None:
    attempt = _start(client, session).json()
    from pycaret_server.db import AcademyExamAttempt

    with db_session() as db:
        db.execute(
            update(AcademyExamAttempt).values(expires_at=datetime.now(UTC) - timedelta(seconds=120))
        )
        db.commit()
    r = client.post(
        f"{BASE}/me/exams/attempts/{attempt['id']}/submit",
        json={"answers": _answers(attempt["id"], 20)},
        headers=auth(session),
    )
    assert r.status_code == 410 and r.json()["detail"]["code"] == "attempt_expired"
    got = client.get(f"{BASE}/me/exams/attempts/{attempt['id']}", headers=auth(session)).json()
    assert got["status"] == "expired" and got["result"]["passed"] is False
    assert client.get(f"{BASE}/me/certificates", headers=auth(session)).json() == {
        "certificates": []
    }


def test_abandoned_attempt_expires_when_status_is_read(client, session) -> None:
    attempt = _start(client, session).json()
    from pycaret_server.db import AcademyExamAttempt

    with db_session() as db:
        db.execute(
            update(AcademyExamAttempt).values(expires_at=datetime.now(UTC) - timedelta(hours=1))
        )
        db.commit()
    status = client.get(f"{BASE}/me/exams/{COURSE}", headers=auth(session)).json()
    assert status["open_attempt"] is None and status["attempts_used"] == 1
    assert status["last_result"]["status"] == "expired"
    assert _start(client, session).json()["id"] != attempt["id"]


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
        json={"answers": _answers(attempt["id"], 20)},
        headers=auth(session),
    ).json()["certificate"]


def test_public_verification_shows_no_email(client, session) -> None:
    cert = _pass(client, session)
    r = client.get(f"{BASE}/certificates/{cert['code']}", headers={"Origin": ORIGIN})
    assert r.status_code == 200
    assert r.headers["access-control-allow-origin"] == ORIGIN
    body = r.json()
    assert body["status"] == "valid" and body["name"] == "Ada Lovelace"
    assert body["course_id"] == COURSE and body["issued_at"]
    assert "ada@example.com" not in json.dumps(body) and "email" not in body
    # Lower case and missing dashes still match.
    loose = cert["code"].lower().replace("-", "")
    assert client.get(f"{BASE}/certificates/{loose}").json()["code"] == cert["code"]
    assert client.get(f"{BASE}/certificates/MLF-0000-0000-0000").status_code == 404
    assert client.get(f"{BASE}/certificates/garbage").status_code == 404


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
    [("en", b"Certificate of completion"), ("es", b"Certificado de finalizaci\\363n")],
)
def test_pdf_download_for_the_owner_only(client, session, outbox, locale, words) -> None:
    cert = _pass(client, session)
    url = f"{BASE}/me/certificates/{cert['code']}/pdf"
    r = client.get(url, params={"locale": locale}, headers=auth(session))
    assert r.status_code == 200 and r.headers["content-type"] == "application/pdf"
    assert cert["code"] in r.headers["content-disposition"]
    pdf = r.content
    assert pdf.startswith(b"%PDF-1.4") and pdf.rstrip().endswith(b"%%EOF")
    assert words in pdf and cert["code"].encode() in pdf and b"Ada Lovelace" in pdf
    assert b"learning.mlflow.es" in pdf
    other = sign_up(client, outbox, name="Bob", email="bob@example.com")
    assert client.get(url, headers=auth(other)).status_code == 404
    assert client.get(url).status_code == 401


def test_delete_me_removes_certificates(client, session) -> None:
    cert = _pass(client, session)
    assert client.delete(f"{BASE}/me", headers=auth(session)).status_code == 204
    assert client.get(f"{BASE}/certificates/{cert['code']}").status_code == 404


def test_pdf_writer_handles_unicode_and_long_names() -> None:
    from pycaret_server.academy.pdf import certificate_text, render_certificate_pdf, text_width

    t = certificate_text(
        locale="en",
        name="Zoë 李 " + "Bartholomew-Featherstonehaugh " * 4,
        course_title="Mlflow Foundations",
        score=1.0,
        issued_at=datetime(2026, 11, 22, tzinfo=UTC),
        code="MLF-AAAA-BBBB-CCCC",
        verify_url="https://learning.mlflow.es/verify/?code=MLF-AAAA-BBBB-CCCC",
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
    assert script.get_heads() == ["d5a8e3c1f7b2"]
    assert script.get_revision("d5a8e3c1f7b2").down_revision == "c8f4d2a6e9b1"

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
    } <= tables
    _run_alembic("downgrade", "c8f4d2a6e9b1", url=url)
    con = sqlite3.connect(db_file)
    tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    con.close()
    assert not any(t.startswith("academy_") for t in tables)
