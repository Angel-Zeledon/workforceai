"""The thirteen ready-made use cases: data, text, downloads, usage and an end-to-end run each.

Training runs on a small sample of each case's data so the suite stays fast; the
score ranges documented for each case are checked on the full file by the
``slow`` test.
"""

from __future__ import annotations

import csv
import io
from collections.abc import Generator

import pandas as pd
import pytest
from _timeouts import scaled
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from pycaret_server import use_case_data
from pycaret_server.use_case_templates import TEMPLATES
from pycaret_server.use_case_text import LANGS, TEXT

IDS = [t.id for t in TEMPLATES]
#: The ids that shipped before the gallery grew; they must keep working.
LEGACY_IDS = ("churn-prediction", "price-regression", "credit-default", "customer-segmentation")


@pytest.fixture
def client(tmp_path, monkeypatch) -> Generator[TestClient]:
    db_file = tmp_path / "test.db"
    monkeypatch.setenv("PYCARET_DATABASE_URL", f"sqlite:///{db_file}")
    monkeypatch.setenv("PYCARET_JWT_SECRET", "test-secret-only")
    monkeypatch.setenv("PYCARET_ARTIFACT_DIR", str(tmp_path / "artifacts"))
    monkeypatch.setenv("PYCARET_RUNS_BACKEND", "inprocess")

    from pycaret_server.config import get_settings

    get_settings.cache_clear()

    from pycaret_server.db import session as sess_mod

    sess_mod.engine = create_engine(
        f"sqlite:///{db_file}", connect_args={"check_same_thread": False}, future=True
    )
    sess_mod.session_factory = sessionmaker(
        bind=sess_mod.engine, autocommit=False, autoflush=False, expire_on_commit=False
    )

    from pycaret_server.app import create_app
    from pycaret_server.db import Base
    from pycaret_server.runs.orchestrator import reset_orchestrator

    Base.metadata.create_all(sess_mod.engine)
    reset_orchestrator()
    with TestClient(create_app()) as c:
        yield c
    reset_orchestrator()


def _auth(client: TestClient) -> tuple[dict, str]:
    r = client.post(
        "/api/v1/setup/bootstrap",
        json={
            "email": "admin@example.com",
            "password": "supersecret",
            "display_name": "Admin",
            "workspace_name": "Default",
        },
    )
    headers = {"Authorization": f"Bearer {r.json()['access_token']}"}
    ws_id = client.get("/api/v1/workspaces", headers=headers).json()[0]["id"]
    return headers, ws_id


# ── data ─────────────────────────────────────────────────────────────────


def test_legacy_ids_are_still_registered() -> None:
    assert set(LEGACY_IDS) <= set(IDS)
    assert len(IDS) == 13


@pytest.mark.parametrize("name", use_case_data.DATASET_NAMES)
def test_generator_is_deterministic(name: str) -> None:
    a, truth_a = use_case_data.generate(name)
    b, truth_b = use_case_data.generate(name)
    pd.testing.assert_frame_equal(a, b)
    assert use_case_data.to_csv_bytes(a) == use_case_data.to_csv_bytes(b)
    assert (truth_a is None) == (truth_b is None)


@pytest.mark.parametrize("name", use_case_data.DATASET_NAMES)
def test_committed_file_is_what_the_generator_writes(name: str) -> None:
    from pycaret_server.api.sample_data import _datasets_dir

    frame, _ = use_case_data.generate(name)
    on_disk = (_datasets_dir() / f"{name}.csv").read_bytes().replace(b"\r\n", b"\n")
    assert on_disk == use_case_data.to_csv_bytes(frame)
    assert len(on_disk) < 2 * 1024 * 1024, "a case dataset must stay under 2 MB"


def test_docker_image_ships_the_case_datasets() -> None:
    """The API image copies the whole ``datasets/`` tree and the build context keeps it."""
    from pathlib import Path

    root = Path(__file__).resolve().parents[3]
    dockerfile = root / "infra" / "docker" / "Dockerfile.api"
    ignore = root / ".dockerignore"
    if not dockerfile.is_file() or not ignore.is_file():
        pytest.skip("not running from a repository checkout")
    assert "COPY --chown=pycaret:pycaret datasets ./datasets" in dockerfile.read_text("utf-8")
    ignored = [
        line.strip()
        for line in ignore.read_text("utf-8").splitlines()
        if line.strip() and not line.startswith("#")
    ]
    assert not any(
        line.lstrip("/").startswith("datasets") or line in ("*.csv", "**/*.csv") for line in ignored
    )
    for name in use_case_data.DATASET_NAMES:
        assert (root / "datasets" / f"{name}.csv").is_file()


def test_anomaly_truth_is_not_in_the_file() -> None:
    frame, truth = use_case_data.generate("caso_transacciones")
    assert truth is not None and truth.sum() > 0 and len(truth) == len(frame)
    assert not any("anom" in c or "fraud" in c for c in frame.columns)


def test_catalog_row_matches_the_file() -> None:
    from pycaret_server.api.sample_data import _read_catalog

    catalog = {s.name: s for s in _read_catalog()}
    for t in TEMPLATES:
        frame, _ = use_case_data.generate(t.sample_dataset)
        row = catalog[t.sample_dataset]
        assert row.available and row.instances == len(frame), t.id
        assert row.attributes == len(frame.columns), t.id
        assert row.has_missing == bool(frame.isna().any().any()), t.id


@pytest.mark.parametrize("name", use_case_data.DATASET_NAMES)
def test_data_has_quirks_and_no_real_people(name: str) -> None:
    frame, _ = use_case_data.generate(name)
    # Every case has at least one gap to fill, and identifiers are plain codes.
    assert frame.isna().any().any()
    for col in frame.columns:
        if col.startswith("id_") and col != "id_producto":
            assert frame[col].str.match(r"^[A-Z]\d+$").all()


# ── text ─────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("template", TEMPLATES, ids=lambda t: t.id)
def test_every_column_and_step_is_explained_in_both_languages(template) -> None:
    for lang in LANGS:
        text = TEXT[template.id][lang]
        assert set(text["columns"]) == {c.name for c in template.columns}, (template.id, lang)
        assert set(text["steps"]) == {s["id"] for s in template.steps}, (template.id, lang)
        for key in (
            "title",
            "description",
            "problem",
            "who",
            "metric_why",
            "models_why",
            "own_data",
            "result_use",
        ):
            assert text[key].strip(), (template.id, lang, key)
    assert TEXT[template.id]["es"]["problem"] != TEXT[template.id]["en"]["problem"]


def test_list_is_localised_and_complete(client: TestClient) -> None:
    headers, _ = _auth(client)
    en = {t["id"]: t for t in client.get("/api/v1/use-case-templates", headers=headers).json()}
    es = {
        t["id"]: t for t in client.get("/api/v1/use-case-templates?lang=es", headers=headers).json()
    }
    assert set(en) == set(es) == set(IDS)
    for tid in IDS:
        assert en[tid]["problem"] != es[tid]["problem"]
        assert [c["name"] for c in en[tid]["columns"]] == [c["name"] for c in es[tid]["columns"]]
        assert all(c["meaning"] for c in es[tid]["columns"])
        assert en[tid]["expected"]["metric"] and en[tid]["minutes"] >= 1
    # An unknown language falls back to English.
    other = client.get("/api/v1/use-case-templates?lang=xx", headers=headers).json()
    assert {t["id"]: t["title"] for t in other} == {i: en[i]["title"] for i in IDS}


# ── own-data template ────────────────────────────────────────────────────


@pytest.mark.parametrize("template", TEMPLATES, ids=lambda t: t.id)
def test_template_download_columns_match_the_dataset(client: TestClient, template) -> None:
    headers, _ = _auth(client)
    base = f"/api/v1/use-case-templates/{template.id}/data-template"
    r = client.get(f"{base}?format=csv", headers=headers)
    assert r.status_code == 200
    assert "attachment" in r.headers["content-disposition"]
    rows = list(csv.reader(io.StringIO(r.content.decode("utf-8-sig"))))
    assert rows[0] == [c.name for c in template.columns]
    assert len(rows) == 4 and all(len(row) == len(rows[0]) for row in rows)

    x = client.get(f"{base}?format=xlsx&lang=es", headers=headers)
    assert x.status_code == 200
    from openpyxl import load_workbook

    wb = load_workbook(io.BytesIO(x.content))
    assert wb.sheetnames == ["data", "columns"]
    header = [c.value for c in wb["data"][1]]
    assert header == [c.name for c in template.columns]
    guide = {row[0].value: row[3].value for row in wb["columns"].iter_rows(min_row=2)}
    assert guide == TEXT[template.id]["es"]["columns"]


def test_template_download_rejects_unknown_case_and_format(client: TestClient) -> None:
    headers, _ = _auth(client)
    assert (
        client.get("/api/v1/use-case-templates/nope/data-template", headers=headers).status_code
        == 404
    )
    url = "/api/v1/use-case-templates/churn-prediction/data-template?format=pdf"
    assert client.get(url, headers=headers).status_code == 422
    assert (
        client.get("/api/v1/use-case-templates/churn-prediction/data-template").status_code == 401
    )


# ── usage ────────────────────────────────────────────────────────────────


def test_usage_reports_cases_that_already_have_a_project(client: TestClient) -> None:
    headers, ws = _auth(client)
    usage_url = f"/api/v1/workspaces/{ws}/use-case-templates/usage"
    assert client.get(usage_url, headers=headers).json() == {}
    first = client.post(
        f"/api/v1/workspaces/{ws}/use-case-templates/lead-scoring/use", headers=headers
    ).json()
    usage = client.get(usage_url, headers=headers).json()
    assert set(usage) == {"lead-scoring"}
    assert usage["lead-scoring"]["pipeline_spec_id"] == first["pipeline_spec_id"]
    second = client.post(
        f"/api/v1/workspaces/{ws}/use-case-templates/lead-scoring/use", headers=headers
    ).json()
    assert (
        client.get(usage_url, headers=headers).json()["lead-scoring"]["project_id"]
        == (second["project_id"])
    )
    assert client.get(usage_url).status_code == 401


# ── end to end ───────────────────────────────────────────────────────────


def _sample_records(template, n: int = 240) -> list[dict]:
    """A small, representative slice of the case's data as inline run records."""
    frame, _ = use_case_data.generate(template.sample_dataset)
    if template.task != "time_series" and len(frame) > n:
        frame = frame.sample(n, random_state=0).sort_index()
    return frame.astype(object).where(frame.notna(), None).to_dict(orient="records")


@pytest.mark.parametrize("template", TEMPLATES, ids=lambda t: t.id)
def test_each_case_trains_end_to_end_on_a_small_sample(client: TestClient, template) -> None:
    pytest.importorskip("sktime") if template.task == "time_series" else None
    pytest.importorskip("pyod") if template.task == "anomaly" else None
    from pycaret_server.db import Trial
    from pycaret_server.db import session as sess_mod
    from pycaret_server.runs.orchestrator import get_orchestrator

    headers, ws = _auth(client)
    used = client.post(
        f"/api/v1/workspaces/{ws}/use-case-templates/{template.id}/use", headers=headers
    )
    assert used.status_code == 201, used.text
    spec_id = used.json()["pipeline_spec_id"]
    r = client.post(
        f"/api/v1/pipeline-specs/{spec_id}/execute",
        json={"data_inline": _sample_records(template)},
        headers=headers,
    )
    assert r.status_code == 201, r.text
    run_id = r.json()["id"]
    get_orchestrator().wait_for(run_id, timeout=scaled(240))
    run = client.get(f"/api/v1/runs/{run_id}", headers=headers).json()
    assert run["status"] == "succeeded", run
    with sess_mod.session_factory() as db:
        trials = db.scalars(select(Trial).where(Trial.run_id == run_id)).all()
    real = [t for t in trials if not t.is_baseline]
    assert {t.model_id for t in real} == set(template.algorithms)
    assert all(t.status == "succeeded" for t in real), [(t.model_id, t.error) for t in real]
    if template.metric not in ("share_flagged", "Silhouette"):
        assert all(template.metric in (t.metrics or {}) for t in real)


@pytest.mark.slow
@pytest.mark.parametrize("template", TEMPLATES, ids=lambda t: t.id)
def test_documented_score_range_holds_on_the_full_sample(client: TestClient, template) -> None:
    """The range shown in the gallery is what a real run of the case produces."""
    from pycaret_server.db import Trial
    from pycaret_server.db import session as sess_mod
    from pycaret_server.runs.orchestrator import get_orchestrator

    if template.metric in ("share_flagged", "Silhouette"):
        pytest.skip("unsupervised ranges come from scripts/measure_use_cases.py")
    headers, ws = _auth(client)
    used = client.post(
        f"/api/v1/workspaces/{ws}/use-case-templates/{template.id}/use", headers=headers
    ).json()
    r = client.post(
        f"/api/v1/pipeline-specs/{used['pipeline_spec_id']}/execute",
        json={"data_source_id": used["data_source_id"]},
        headers=headers,
    )
    assert r.status_code == 201, r.text
    get_orchestrator().wait_for(r.json()["id"], timeout=scaled(600))
    with sess_mod.session_factory() as db:
        trials = db.scalars(select(Trial).where(Trial.run_id == r.json()["id"])).all()
    scores = [
        (t.metrics or {}).get(template.metric)
        for t in trials
        if not t.is_baseline and t.status == "succeeded"
    ]
    scores = [s for s in scores if s is not None]
    assert scores, "no trial produced the case's metric"
    low, high = template.expected
    assert low <= min(scores) and max(scores) <= high, (scores, template.expected)
