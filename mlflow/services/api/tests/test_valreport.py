"""Model validation reports: metric math by hand, lifecycle, immutability, exports, monitoring."""

from __future__ import annotations

import io
import time
from datetime import UTC, datetime, timedelta

import joblib
import numpy as np
import pandas as pd
import pytest
from _project_world import World, client, make_world  # noqa: F401
from _timeouts import scaled
from test_model_report import _pdf_text
from test_security_deploy_authz import _deployment

from pycaret_server.valreport import metrics as M
from pycaret_server.valreport import thresholds as T

# ─────────────────────────────────────────────────────────────── metrics


def test_auc_gini_ks_pr_auc_by_hand():
    y = np.array([0, 0, 0, 0, 1, 1, 1, 1], dtype=float)
    s = np.array([0.1, 0.2, 0.3, 0.6, 0.4, 0.7, 0.8, 0.9])
    # 16 pairs, one misordered (0.6 negative above 0.4 positive)
    assert M.auc(y, s) == pytest.approx(15 / 16)
    assert M.gini(M.auc(y, s)) == pytest.approx(2 * 15 / 16 - 1)
    k = M.ks(y, s)
    assert k["ks"] == pytest.approx(0.75)  # at 0.7: 75% of positives, 0% of negatives above
    assert 0.4 <= k["score_at_max"] <= 0.7
    pr = M.pr_auc(y, s)
    assert pr["base_rate"] == 0.5 and pr["lift"] == pytest.approx(pr["pr_auc"] / 0.5)
    assert M.auc(np.ones(5), np.arange(5.0)) is None  # one class: not measurable


def test_calibration_and_hosmer_lemeshow():
    rng = np.random.RandomState(0)
    s = rng.uniform(0.01, 0.6, 5000)
    y = (rng.uniform(size=5000) < s).astype(float)  # perfectly calibrated
    cal = M.calibration(y, s)
    assert len(cal["bands"]) == 10
    assert cal["bands"][0]["score_from"] >= cal["bands"][-1]["score_to"]  # highest first
    assert cal["hl_dof"] == 8 and cal["hl_p"] > 0.001
    assert cal["ratio_gap"] < 0.1
    bad = M.calibration(y, np.clip(s * 2, 0, 0.99))  # predicts twice the real rate
    assert bad["hl_p"] < 0.001 and bad["ratio_gap"] > 0.4
    assert any(b["flag"] for b in bad["bands"])


def test_rank_ordering_flags_breaks():
    s = np.repeat(np.linspace(0.95, 0.05, 10), 100)
    rates = [0.9, 0.8, 0.7, 0.75, 0.5, 0.4, 0.3, 0.2, 0.1, 0.05]  # decile 4 breaks the order
    y = np.concatenate([(np.arange(100) < r * 100).astype(float) for r in rates])
    out = M.rank_ordering(y, s)
    assert out["breaks"] == 1
    assert [d["break"] for d in out["deciles"]].index(True) == 3


def test_psi_identical_and_shifted():
    rng = np.random.RandomState(1)
    dev = rng.normal(size=5000)
    same = M.psi_numeric(dev, rng.normal(size=5000))
    assert same["psi"] < 0.02 and len(same["bins"]) >= 10
    moved = M.psi_numeric(dev, rng.normal(loc=1.0, size=5000))
    assert moved["psi"] > 0.25
    cat = M.psi_categorical(pd.Series(["a"] * 50 + ["b"] * 50), pd.Series(["a"] * 90 + ["b"] * 10))
    assert cat["psi"] > 0.25
    contribution = sum(b["contribution"] for b in cat["bins"])
    assert contribution == pytest.approx(cat["psi"], abs=1e-4)


def test_traffic_lights_and_threshold_overrides():
    table = T.merged(None)
    assert T.light("auc", 0.75, table) == T.GREEN
    assert T.light("auc", 0.65, table) == T.AMBER
    assert T.light("auc", 0.55, table) == T.RED
    assert T.light("psi_score", 0.10, table) == T.AMBER  # PSI limits are strict
    assert T.light("psi_score", 0.0999, table) == T.GREEN
    assert T.light("psi_score", 0.25, table) == T.RED
    assert T.light("rank_ordering", 0, table) == T.GREEN
    assert T.light("auc", None, table) == T.GREY
    assert T.worst([T.GREEN, T.GREY, T.AMBER]) == T.AMBER
    assert T.worst([T.GREY]) == T.GREY
    tight = T.merged(T.validate({"auc": {"green": 0.8, "amber": 0.7}}))
    assert T.light("auc", 0.75, tight) == T.AMBER
    from pycaret_server.errors import ApiError

    for bad in ({"auc": {"green": 0.6, "amber": 0.7}}, {"nope": {"green": 1, "amber": 2}}, {"auc": {"green": "x"}}):
        with pytest.raises(ApiError) as exc:
            T.validate(bad)
        assert exc.value.code == "valreport_bad_threshold"


# ─────────────────────────────────────────────────────────────── fixtures


def _frame(n: int = 2000, seed: int = 5, shift: float = 0.0) -> pd.DataFrame:
    rng = np.random.RandomState(seed)
    a = rng.normal(loc=shift, size=n)
    b = rng.normal(size=n)
    seg = rng.choice(["north", "south", "east"], n)
    logit = -1.6 + 1.4 * a + 0.5 * b
    y = np.where(rng.uniform(size=n) < 1 / (1 + np.exp(-logit)), "bad", "good")
    start = datetime(2025, 1, 1)
    day = [start + timedelta(days=int(d)) for d in np.sort(rng.randint(0, 360, n))]
    return pd.DataFrame(
        {"a": a, "b": b, "seg": seg, "open_date": [d.strftime("%Y-%m-%d") for d in day], "y": y,
         "yr": 10 * a + 2 * b + rng.normal(scale=2, size=n)}
    )


def _fit(df: pd.DataFrame, task: str):
    from sklearn.compose import ColumnTransformer
    from sklearn.linear_model import LinearRegression, LogisticRegression
    from sklearn.pipeline import Pipeline
    from sklearn.preprocessing import OneHotEncoder

    pre = ColumnTransformer(
        [("cat", OneHotEncoder(handle_unknown="ignore"), ["seg"]), ("num", "passthrough", ["a", "b"])],
        remainder="drop",
    )
    est = LogisticRegression(max_iter=500) if task == "classification" else LinearRegression()
    pipe = Pipeline([("pre", pre), ("model", est)])
    pipe.fit(df[["a", "b", "seg"]], df["y"])
    return pipe


def _setup(w: World, task: str = "classification", *, classes: int = 2) -> pd.DataFrame:
    from pycaret_server.db import Run, Trial
    from pycaret_server.db import session as sess_mod
    from pycaret_server.storage import get_object_store

    df = _frame()
    if task == "classification":
        df = df.drop(columns=["yr"])
        if classes == 3:
            df["y"] = np.where(df["a"] > 0.8, "high", np.where(df["a"] > -0.5, "mid", "low"))
    else:
        df = df.drop(columns=["y"]).rename(columns={"yr": "y"})
    buf = io.BytesIO()
    joblib.dump(_fit(df, task), buf)
    stored = get_object_store().put_bytes("t/valreport.pkl", buf.getvalue())
    with sess_mod.session_factory() as db:
        run = db.get(Run, w.run)
        run.snapshot = {
            "task": task,
            "target": "y",
            "setup_params": {"fold": 5, "train_size": 0.7, "session_id": 1},
            "data_inline": df.to_dict(orient="records"),
            "data_inline_rows": len(df),
        }
        t = db.get(Trial, w.trial)
        t.stored_path, t.name, t.model_id = stored, "Scorecard", "lr"
        t.metrics = {"AUC": 0.8}
        t.explain = {"status": "ok", "importance": [{"column": "a", "mean": 0.3}, {"column": "b", "mean": 0.1}]}
        db.commit()
    return df


@pytest.fixture
def world(client) -> World:  # noqa: F811
    return make_world(client)


def _base(w: World) -> str:
    return f"/api/v1/runs/{w.run}/trials/{w.trial}/validation-reports"


def _create(w: World, who: str = "editor", **body) -> dict:
    r = w.client.post(_base(w), json=body, headers=w.h(who))
    assert r.status_code == 201, r.text
    return r.json()


def _patch(w: World, rid: str, body: dict, who: str = "editor"):
    return w.client.patch(f"/api/v1/validation-reports/{rid}", json=body, headers=w.h(who))


class _Outcome:
    """A finished computation, read like a response: 200 + the report, or 422 + the coded error."""

    def __init__(self, status_code: int, body: dict) -> None:
        self.status_code, self._body = status_code, body
        self.text = str(body)

    def json(self) -> dict:
        return self._body


def _wait_job(w: World, job_id: str, who: str = "admin") -> dict:
    deadline = time.time() + scaled(180)
    while time.time() < deadline:
        job = w.client.get(f"/api/v1/validation-report-jobs/{job_id}", headers=w.h(who)).json()
        if job["status"] not in ("queued", "running"):
            return job
        time.sleep(0.2)
    raise AssertionError("the computation did not finish")


def _finish(w: World, queued, who: str):
    """Wait for a 202 job; any other answer (403, 409, ...) is returned as it is."""
    if queued.status_code != 202:
        return queued
    job = _wait_job(w, queued.json()["id"], who)
    if job["status"] != "succeeded":
        return _Outcome(422, {**(job["error"] or {}), "job": job})
    rid = job["result"]["report_id"]
    return w.client.get(f"/api/v1/validation-reports/{rid}", headers=w.h(who))


def _run(w: World, rid: str, who: str = "editor", lang: str = "en"):
    queued = w.client.post(f"/api/v1/validation-reports/{rid}/run", params={"lang": lang}, headers=w.h(who))
    return _finish(w, queued, who)


def _monitor(w: World, dep: str, who: str = "admin"):
    queued = w.client.post(f"/api/v1/deployments/{dep}/validation-monitoring/run", headers=w.h(who))
    return _finish(w, queued, who)


def _tests(body: dict) -> dict[str, dict]:
    return {t["key"]: t for t in body["results"]["tests"]}


# ─────────────────────────────────────────────────────────────── lifecycle


def test_options_list_classes_columns_and_default_limits(world: World) -> None:
    _setup(world)
    r = world.client.get(_base(world), headers=world.h("viewer"))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["items"] == [] and body["can_write"] is True
    opts = body["options"]
    assert opts["supported"] is True and opts["task"] == "classification"
    assert opts["classes"] == ["bad", "good"]
    assert opts["default_positive_class"] == "bad"  # the rarer class
    assert opts["date_column"] == "open_date"
    assert {c["column"] for c in opts["columns"]} >= {"a", "b", "seg", "open_date"}
    assert opts["thresholds"]["auc"] == {"direction": "higher", "green": 0.7, "amber": 0.6}


def test_full_lifecycle_run_finalize_and_immutability(world: World) -> None:
    w = world
    _setup(w)
    rep = _create(w, title="Retail scorecard 2025")
    assert rep["status"] == "draft" and rep["version"] == 1 and rep["artifact_sha256"]
    rid = rep["id"]
    r = _patch(
        w,
        rid,
        {
            "texts": {"scope": "Retail cards", "purpose": "Approve or decline", "limitations": "One year"},
            "config": {"segment_columns": ["seg"], "thresholds": {"auc": {"green": 0.72, "amber": 0.62}}},
        },
    )
    assert r.status_code == 200, r.text
    assert r.json()["texts"]["scope"] == "Retail cards" and r.json()["config"]["segment_columns"] == ["seg"]

    # Finalizing needs results first.
    assert w.client.post(f"/api/v1/validation-reports/{rid}/finalize", headers=w.h("editor")).json()["code"] == "valreport_not_run"

    r = _run(w, rid)
    assert r.status_code == 200, r.text
    body = r.json()
    res = body["results"]
    tests = _tests(body)
    assert set(tests) == set(T.CLASSIFICATION_TESTS)
    assert tests["auc"]["value"] > 0.7 and tests["auc"]["green"] == 0.72  # the override is used
    assert tests["auc"]["gini"] == pytest.approx(2 * tests["auc"]["value"] - 1, abs=1e-5)
    assert tests["ks"]["value"] > 0.2
    assert tests["auc_drop"]["light"] == T.GREY and tests["auc_drop"]["reason"] == "no_out_of_time_sample"
    assert body["overall"] == T.worst([t["light"] for t in tests.values()])
    assert res["performance"]["holdout"]["rows"] == 600
    assert len(res["calibration"]["bands"]) == 10
    assert len(res["rank_ordering"]["deciles"]) == 10
    assert res["stability"]["comparison"] == "holdout" and res["stability"]["score"]["psi"] < 0.1
    assert {v["column"] for v in res["stability"]["variables"]} == {"a", "b", "seg"}
    seg = res["segments"][0]
    assert seg["column"] == "seg" and {g["group"] for g in seg["groups"]} == {"north", "south", "east"}
    drivers = [d["column"] for d in res["sensitivity"]["drivers"]]
    assert drivers[0] == "a" and "seg" not in drivers
    assert res["model"]["positive_class"] == "bad" and res["model"]["split"]["kind"] == "random"
    samples = {s["sample"]: s for s in res["data"]["samples"]}
    assert samples["development"]["rows"] == 1400 and samples["holdout"]["period"]["column"] == "open_date"
    assert res["thresholds"]["auc"]["green"] == 0.72

    # Conclusion is required, then the report is frozen.
    fin = w.client.post(f"/api/v1/validation-reports/{rid}/finalize", headers=w.h("editor"))
    assert fin.status_code == 422 and fin.json()["code"] == "valreport_conclusion_required"
    assert _patch(w, rid, {"texts": {"conclusion": "Fit for use with quarterly monitoring."}}).status_code == 200
    fin = w.client.post(f"/api/v1/validation-reports/{rid}/finalize", headers=w.h("editor"))
    assert fin.status_code == 200, fin.text
    final = fin.json()
    assert final["status"] == "final" and len(final["content_sha256"]) == 64 and final["integrity_ok"] is True
    assert final["finalized_by"]

    got = w.client.get(f"/api/v1/validation-reports/{rid}", headers=w.h("viewer")).json()
    assert got["integrity_ok"] is True and got["content_sha256"] == final["content_sha256"]
    for resp in (
        _patch(w, rid, {"texts": {"conclusion": "changed"}}),
        _run(w, rid),
        w.client.post(f"/api/v1/validation-reports/{rid}/finalize", headers=w.h("editor")),
        w.client.delete(f"/api/v1/validation-reports/{rid}", headers=w.h("editor")),
    ):
        assert resp.status_code == 409 and resp.json()["code"] == "valreport_final_immutable"

    # A new version starts from the final one's texts and settings.
    v2 = _create(w, from_report_id=rid)
    assert v2["version"] == 2 and v2["status"] == "draft" and v2["results"] is None
    assert v2["texts"]["scope"] == "Retail cards" and v2["config"]["segment_columns"] == ["seg"]
    assert w.client.delete(f"/api/v1/validation-reports/{v2['id']}", headers=w.h("editor")).status_code == 204
    listed = w.client.get(_base(w), headers=w.h("viewer")).json()["items"]
    assert [i["version"] for i in listed] == [1] and listed[0]["lights"][listed[0]["overall"]] >= 1


def test_tampering_is_detected(world: World) -> None:
    w = world
    _setup(w)
    rid = _create(w)["id"]
    _patch(w, rid, {"texts": {"conclusion": "ok"}})
    assert _run(w, rid).status_code == 200
    assert w.client.post(f"/api/v1/validation-reports/{rid}/finalize", headers=w.h("editor")).status_code == 200
    from pycaret_server.db import ValidationReport
    from pycaret_server.db import session as sess_mod

    with sess_mod.session_factory() as db:
        r = db.get(ValidationReport, rid)
        r.texts = {**r.texts, "conclusion": "edited behind the API"}
        db.commit()
    assert w.client.get(f"/api/v1/validation-reports/{rid}", headers=w.h("viewer")).json()["integrity_ok"] is False


def test_permissions(world: World) -> None:
    w = world
    _setup(w)
    assert w.client.post(_base(w), json={}, headers=w.h("viewer")).status_code == 403
    assert w.client.get(_base(w)).status_code == 401
    assert w.client.get(_base(w), headers=w.h("outsider")).status_code in (403, 404)
    rid = _create(w)["id"]
    assert w.client.get(f"/api/v1/validation-reports/{rid}", headers=w.h("viewer")).status_code == 200
    assert _patch(w, rid, {"title": "x"}, who="viewer").status_code == 403
    assert _run(w, rid, who="viewer").status_code == 403
    assert w.client.get(f"/api/v1/validation-reports/{rid}", headers=w.h("outsider")).status_code in (403, 404)
    assert w.client.get("/api/v1/validation-reports/nope", headers=w.h("admin")).json()["code"] == "valreport_not_found"


def test_bad_input_is_refused(world: World) -> None:
    w = world
    _setup(w)
    rid = _create(w)["id"]
    long = _patch(w, rid, {"texts": {"scope": "x" * 8001}})
    assert long.status_code == 422 and long.json()["code"] == "valreport_text_too_long"
    bad = _patch(w, rid, {"config": {"thresholds": {"auc": {"green": 0.5, "amber": 0.9}}}})
    assert bad.status_code == 422 and bad.json()["code"] == "valreport_bad_threshold"
    assert _patch(w, rid, {"config": {"segment_columns": [f"c{i}" for i in range(6)]}}).status_code == 422
    nf = _patch(w, rid, {"config": {"oot_data_source_id": "missing"}})
    assert nf.status_code == 404 and nf.json()["code"] == "valreport_data_source_not_found"
    assert _patch(w, rid, {"config": {"positive_class": "maybe"}}).status_code == 200
    r = _run(w, rid)
    assert r.status_code == 422 and r.json()["code"] == "valreport_unknown_class"


def test_positive_class_choice_flips_the_score(world: World) -> None:
    w = world
    _setup(w)
    rid = _create(w)["id"]
    _patch(w, rid, {"config": {"positive_class": "good"}})
    body = _run(w, rid).json()
    assert body["results"]["model"]["positive_class"] == "good"
    assert _tests(body)["auc"]["value"] > 0.7  # same ranking power from the other side


def _source(w: World, monkeypatch, frame: pd.DataFrame, name: str = "oot") -> str:
    from pycaret_server.api import data_sources
    from pycaret_server.db import DataSource
    from pycaret_server.db import session as sess_mod

    with sess_mod.session_factory() as db:
        ds = DataSource(workspace_id=w.ws, name=name, kind="csv_upload", config={}, created_by=w.ids["admin"])
        db.add(ds)
        db.commit()
        ds_id = ds.id
    frames = getattr(w, "_frames", {})
    frames[ds_id] = frame
    w._frames = frames  # type: ignore[attr-defined]
    monkeypatch.setattr(data_sources, "read_source_frame", lambda db, ds: w._frames[ds.id].copy())
    return ds_id


def test_out_of_time_sample_measures_drop_and_stability(world: World, monkeypatch) -> None:
    w = world
    _setup(w)
    oot = _frame(n=800, seed=9, shift=0.8).drop(columns=["yr"])
    oot.loc[oot.index[:20], "y"] = None  # no outcome yet: excluded
    ds = _source(w, monkeypatch, oot)
    rid = _create(w)["id"]
    assert _patch(w, rid, {"config": {"oot_data_source_id": ds}}).status_code == 200
    r = _run(w, rid)
    assert r.status_code == 200, r.text
    res = r.json()["results"]
    tests = _tests(r.json())
    assert tests["auc_drop"]["light"] != T.GREY and tests["auc_drop"]["reference"] is not None
    assert res["performance"]["out_of_time"]["rows"] == 780
    assert res["stability"]["comparison"] == "out_of_time"
    assert tests["psi_score"]["value"] > 0.1  # the population moved
    csi = {v["column"]: v["psi"] for v in res["stability"]["variables"]}
    assert csi["a"] > 0.25 and csi["b"] < 0.1
    assert tests["csi_max"]["column"] == "a" and tests["csi_max"]["light"] == T.RED
    assert res["data"]["exclusions"]["out_of_time_rows_without_target"] == 20

    missing = _source(w, monkeypatch, oot.drop(columns=["b"]), name="no-b")
    _patch(w, rid, {"config": {"oot_data_source_id": missing}})
    r = _run(w, rid)
    assert r.status_code == 422 and r.json()["code"] == "valreport_source_missing_columns"


def test_regression_report(world: World) -> None:
    w = world
    _setup(w, "regression")
    rid = _create(w)["id"]
    _patch(w, rid, {"config": {"segment_columns": ["seg"]}})
    r = _run(w, rid)
    assert r.status_code == 200, r.text
    tests = _tests(r.json())
    assert set(tests) == set(T.REGRESSION_TESTS)
    assert tests["r2"]["value"] > 0.8 and tests["r2"]["light"] == T.GREEN
    assert tests["segment_mae_ratio"]["value"] is not None
    assert r.json()["results"]["model"]["positive_class"] is None


def test_multiclass_is_refused(world: World) -> None:
    w = world
    _setup(w, classes=3)
    assert w.client.get(_base(w), headers=w.h("viewer")).json()["options"]["reason"] == "valreport_needs_two_classes"
    rid = _create(w)["id"]
    r = _run(w, rid)
    assert r.status_code == 422 and r.json()["code"] == "valreport_needs_two_classes"


# ─────────────────────────────────────────────────────────────── exports


def test_pdf_and_json_exports_are_audited(world: World) -> None:
    w = world
    _setup(w)
    rid = _create(w, title="Scorecard")["id"]
    _patch(w, rid, {"texts": {"scope": "Tarjetas", "conclusion": "Apto para uso."}, "config": {"segment_columns": ["seg"]}})
    _run(w, rid, lang="es")
    draft = w.client.get(f"/api/v1/validation-reports/{rid}/report.pdf", params={"lang": "es"}, headers=w.h("viewer"))
    assert draft.status_code == 200 and draft.headers["content-type"] == "application/pdf"
    text = _pdf_text(draft.content)
    assert "BORRADOR" in text and "Calibración por banda de puntuación" in text and "Apto para uso." in text
    assert "Ordenación" in text and "Sensibilidad" in text and "certificación" in text
    w.client.post(f"/api/v1/validation-reports/{rid}/finalize", headers=w.h("editor"))
    en = _pdf_text(
        w.client.get(f"/api/v1/validation-reports/{rid}/report.pdf", params={"lang": "en"}, headers=w.h("viewer")).content
    )
    assert "Summary of tests" in en and "Validator's conclusion" in en and "Content sha256" in en
    assert "DRAFT" not in en

    j = w.client.get(f"/api/v1/validation-reports/{rid}/report.json", params={"lang": "en"}, headers=w.h("viewer"))
    assert j.status_code == 200, j.text
    doc = j.json()
    assert doc["format"] == "mymlflow.validation-report" and doc["report"]["status"] == "final"
    assert doc["integrity"]["content_sha256"] == doc["report"]["content_sha256"]
    assert "auditor" in doc["disclaimer"]

    from pycaret_server.db import AuditLog
    from pycaret_server.db import session as sess_mod

    with sess_mod.session_factory() as db:
        rows = db.query(AuditLog).filter(AuditLog.action == "validation_report.export").all()
    assert {r.payload["format"] for r in rows} == {"pdf", "json"} and len(rows) == 3


def test_export_rate_limit(world: World, monkeypatch) -> None:
    w = world
    _setup(w)
    rid = _create(w)["id"]
    from pycaret_server.config import get_settings

    monkeypatch.setenv("PYCARET_RATE_LIMIT_VALREPORT_EXPORT", "2")
    monkeypatch.setenv("PYCARET_RATE_LIMIT_ENABLED", "true")
    get_settings.cache_clear()
    codes = [
        w.client.get(f"/api/v1/validation-reports/{rid}/report.json", headers=w.h("viewer")).status_code for _ in range(4)
    ]
    get_settings.cache_clear()
    assert codes[:2] == [200, 200] and 429 in codes


# ─────────────────────────────────────────────────────────────── deployments + monitoring


def _dep(w: World, *, rule: bool = True) -> str:
    from pycaret_server.db import Deployment
    from pycaret_server.db import session as sess_mod

    dep = _deployment(w, "val-dep", "workspace")
    with sess_mod.session_factory() as db:
        d = db.get(Deployment, dep)
        d.trial_id, d.run_id = w.trial, w.run
        if rule:
            d.decision_rule = {"trial_id": w.trial, "positive_class": "bad", "threshold": 0.3}
        db.commit()
    return dep


def _live(w: World, dep: str, df: pd.DataFrame, *, days_ago: int = 5, with_outcomes: bool = True) -> None:
    """Score ``df`` with the stored model as a batch run would, then send its outcomes by id."""
    from pycaret_server.db import PredictionOutcome, ScoredRow, Trial
    from pycaret_server.db import session as sess_mod
    from pycaret_server.storage import get_object_store

    with sess_mod.session_factory() as db:
        stored = db.get(Trial, w.trial).stored_path
    pipe = joblib.load(io.BytesIO(get_object_store().get_bytes(stored)))
    proba = pipe.predict_proba(df[["a", "b", "seg"]])[:, list(pipe.classes_).index("bad")]
    when = datetime.now(UTC) - timedelta(days=days_ago)
    with sess_mod.session_factory() as db:
        for i, (p, y) in enumerate(zip(proba, df["y"], strict=True)):
            bid = f"c{i}"
            db.add(
                ScoredRow(
                    deployment_id=dep, workspace_id=w.ws, source="batch", source_id="b1", id_key="customer_id",
                    business_id=bid, predicted="bad" if p >= 0.5 else "good", score=float(p),
                    decision="yes" if p >= 0.3 else "no", control=False, trial_id=w.trial, scored_at=when,
                )
            )
            if with_outcomes:
                db.add(
                    PredictionOutcome(
                        deployment_id=dep, workspace_id=w.ws, business_id=bid, value=str(y),
                        observed_at=when + timedelta(days=2),
                    )
                )
        db.commit()


def test_deployment_tab_lists_reports_and_creates_drafts(world: World) -> None:
    w = world
    _setup(w)
    dep = _dep(w)
    trial_report = _create(w)["id"]
    r = w.client.get(f"/api/v1/deployments/{dep}/validation-reports", headers=w.h("viewer"))
    assert r.status_code == 200, r.text
    body = r.json()
    assert [i["id"] for i in body["items"]] == [trial_report]
    assert body["model"]["trial_id"] == w.trial and body["options"]["decision_threshold"] == 0.3
    assert body["monitoring"]["enabled"] is False and body["can_admin"] is False
    made = w.client.post(f"/api/v1/deployments/{dep}/validation-reports", json={}, headers=w.h("editor"))
    assert made.status_code == 201 and made.json()["deployment_id"] == dep
    res = _run(w, made.json()["id"]).json()["results"]
    assert res["model"]["decision_threshold"] == 0.3
    assert all("decision_flips_up" in d for d in res["sensitivity"]["drivers"])
    assert w.client.post(f"/api/v1/deployments/{dep}/validation-reports", json={}, headers=w.h("wsviewer")).status_code == 403


def test_monitoring_on_outcomes_notifies_when_amber_or_red(world: World, monkeypatch) -> None:
    w = world
    _setup(w)
    dep = _dep(w)
    _live(w, dep, _frame(n=600, seed=11, shift=1.0).drop(columns=["yr"]))
    from pycaret_server import notifications

    sent: list[tuple[str, dict]] = []
    monkeypatch.setattr(notifications, "_fire_webhook", lambda ev, p: sent.append((ev, p)) or "queued")
    monkeypatch.setattr(notifications, "_send_email", lambda db, kind, p: sent.append((kind, p)) or "sent")

    url = f"/api/v1/deployments/{dep}/validation-monitoring"
    assert w.client.put(url, json={"cadence": "quarterly"}, headers=w.h("editor")).status_code == 403
    put = w.client.put(url, json={"cadence": "quarterly", "lookback_days": 90}, headers=w.h("wsadmin"))
    assert put.status_code == 200, put.text
    assert put.json()["enabled"] is True and put.json()["cadence"] == "quarterly"
    from pycaret_server.db import ScheduledJob
    from pycaret_server.db import session as sess_mod

    with sess_mod.session_factory() as db:
        job = db.query(ScheduledJob).filter(ScheduledJob.kind == "validation_monitor").one()
        assert job.schedule == {"cron": "0 6 1 1,4,7,10 *"} and job.target_id == dep

    assert w.client.post(f"{url}/run", headers=w.h("editor")).status_code == 403
    r = _monitor(w, dep, "wsadmin")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["kind"] == "monitoring" and body["status"] == "final" and body["integrity_ok"] is True
    tests = _tests(body)
    assert set(tests) == set(T.MONITORING_CLASSIFICATION_TESTS)
    assert tests["auc"]["value"] > 0.6
    assert tests["psi_score"]["value"] > 0.1  # live scores moved up with the shifted population
    assert tests["override_rate"]["light"] == T.GREY and tests["override_rate"]["reason"] == "no_override_data"
    live = body["results"]["data"]["live"]
    assert live["matured_rows"] == 600 and live["source"] == "outcomes"
    assert body["overall"] in (T.AMBER, T.RED)
    assert [e for e, _ in sent] == ["validation.monitoring", "validation_monitoring"]
    assert sent[0][1]["report_id"] == body["id"] and sent[0][1]["tests"]

    listed = w.client.get(f"/api/v1/deployments/{dep}/validation-reports", headers=w.h("viewer")).json()
    assert listed["items"][0]["kind"] == "monitoring" and listed["monitoring"]["schedule_id"]


def test_monitoring_with_few_outcomes_stays_grey(world: World, monkeypatch) -> None:
    w = world
    _setup(w)
    from pycaret_server import notifications

    monkeypatch.setattr(notifications, "notify_validation_monitoring", lambda db, payload: {})
    dep = _dep(w)
    _live(w, dep, _frame(n=60, seed=12).drop(columns=["yr"]))
    r = _monitor(w, dep)
    assert r.status_code == 200, r.text
    tests = _tests(r.json())
    assert tests["auc"]["light"] == T.GREY and tests["auc"]["reason"] == "not_enough_outcomes"
    assert tests["psi_score"]["light"] != T.GREY  # 60 scored rows are enough for the PSI


def test_monitoring_on_a_data_source_with_overrides(world: World, monkeypatch) -> None:
    w = world
    _setup(w)
    dep = _dep(w)
    df = _frame(n=500, seed=13).drop(columns=["yr"])
    df["officer"] = np.where(np.arange(500) % 4 == 0, "no", "yes")  # often overrides the rule
    ds = _source(w, monkeypatch, df, name="labelled")
    url = f"/api/v1/deployments/{dep}/validation-monitoring"
    nf = w.client.put(url, json={"source": "data_source"}, headers=w.h("admin"))
    assert nf.status_code == 422 and nf.json()["code"] == "valreport_source_required"
    put = w.client.put(
        url,
        json={"source": "data_source", "data_source_id": ds, "decision_column": "officer", "notify": False, "enabled": False},
        headers=w.h("admin"),
    )
    assert put.status_code == 200 and put.json()["enabled"] is False
    r = _monitor(w, dep)
    assert r.status_code == 200, r.text
    body = r.json()
    override = body["results"]["override"]
    assert override["rows"] == 500 and 0.05 < override["rate"] < 0.95
    assert _tests(body)["override_rate"]["value"] == override["rate"]
    assert _tests(body)["auc"]["value"] > 0.7


def test_scheduled_handler_stores_a_report_and_records_errors(world: World) -> None:
    w = world
    _setup(w)
    dep = _dep(w)
    _live(w, dep, _frame(n=300, seed=14).drop(columns=["yr"]))
    w.client.put(
        f"/api/v1/deployments/{dep}/validation-monitoring", json={"notify": False}, headers=w.h("admin")
    )
    from pycaret_server.db import Deployment, ScheduledJob, ValidationReport
    from pycaret_server.db import session as sess_mod
    from pycaret_server.scheduler import JOB_HANDLERS

    with sess_mod.session_factory() as db:
        job_id = db.query(ScheduledJob).filter(ScheduledJob.kind == "validation_monitor").one().id
    JOB_HANDLERS["validation_monitor"](job_id)
    JOB_HANDLERS["validation_monitor"](job_id)
    with sess_mod.session_factory() as db:
        reports = db.query(ValidationReport).filter(ValidationReport.kind == "monitoring").all()
        assert sorted(r.version for r in reports) == [1, 2]
        job = db.get(ScheduledJob, job_id)
        assert job.last_status == "ok" and job.last_run_at is not None
        db.get(Deployment, dep).trial_id = None
        db.get(Deployment, dep).run_id = None
        db.commit()
    # Without a model behind the deployment the tick records the error and stores nothing.
    JOB_HANDLERS["validation_monitor"](job_id)
    with sess_mod.session_factory() as db:
        job = db.get(ScheduledJob, job_id)
        assert job.last_status == "error" and "valreport_model_gone" in (job.last_error or "")
        assert db.query(ValidationReport).filter(ValidationReport.kind == "monitoring").count() == 2


def test_openapi_tag_and_demo_restrictions() -> None:
    from pycaret_server.api.webhooks import VALID_EVENT_TYPES
    from pycaret_server.demo import RESTRICTED_ROUTES
    from pycaret_server.openapi import TAGS

    assert "validation" in {t["name"] for t in TAGS}
    assert "validation.monitoring" in VALID_EVENT_TYPES
    assert ("PUT", "/deployments/{deployment_id}/validation-monitoring") in RESTRICTED_ROUTES
    assert ("POST", "/deployments/{deployment_id}/validation-monitoring/run") in RESTRICTED_ROUTES


# ─────────────────────────────────────────────────────────────── background jobs


def test_run_is_a_background_job_with_progress_cancel_and_one_at_a_time(world: World, monkeypatch) -> None:
    w = world
    _setup(w)
    from pycaret_server.valreport import jobs as J

    monkeypatch.setattr(J, "submit", lambda job_id: None)  # keep the job queued
    rid = _create(w)["id"]
    _patch(w, rid, {"texts": {"conclusion": "ok"}})
    queued = w.client.post(f"/api/v1/validation-reports/{rid}/run", headers=w.h("editor"))
    assert queued.status_code == 202, queued.text
    job = queued.json()
    assert job["status"] == "queued" and job["mode"] == "validation" and job["report_id"] == rid
    assert job["progress"] == {"phase": "queued", "done": 0, "total": 4}
    assert w.client.get(f"/api/v1/validation-reports/{rid}", headers=w.h("viewer")).json()["job"]["id"] == job["id"]

    again = w.client.post(f"/api/v1/validation-reports/{rid}/run", headers=w.h("editor"))
    assert again.status_code == 409 and again.json()["code"] == "valreport_already_running"
    for resp in (
        w.client.post(f"/api/v1/validation-reports/{rid}/finalize", headers=w.h("editor")),
        w.client.delete(f"/api/v1/validation-reports/{rid}", headers=w.h("editor")),
    ):
        assert resp.status_code == 409 and resp.json()["code"] == "valreport_already_running"

    url = f"/api/v1/validation-report-jobs/{job['id']}"
    assert w.client.get(url, headers=w.h("viewer")).status_code == 200
    assert w.client.get(url, headers=w.h("outsider")).status_code in (403, 404)
    assert w.client.post(f"{url}/cancel", headers=w.h("viewer")).status_code == 403
    gone = w.client.get("/api/v1/validation-report-jobs/nope", headers=w.h("admin"))
    assert gone.status_code == 404 and gone.json()["code"] == "valreport_job_not_found"
    c = w.client.post(f"{url}/cancel", headers=w.h("editor"))
    assert c.status_code == 200 and c.json()["status"] == "cancelled"
    assert c.json()["progress"]["phase"] == "cancelled"

    # A cancelled job never writes results, even if a worker picks it up afterwards.
    from pycaret_server.db import Job, ValidationReport
    from pycaret_server.db import session as sess_mod

    with sess_mod.session_factory() as db:
        J.handle_job(db.get(Job, job["id"]), db)
        assert db.get(ValidationReport, rid).results is None
    assert w.client.get(f"/api/v1/validation-reports/{rid}", headers=w.h("viewer")).json()["job"] is None

    # Run for real: phases are reported and the report gets its results.
    second = w.client.post(f"/api/v1/validation-reports/{rid}/run", headers=w.h("editor")).json()
    phases: list[str] = []
    with sess_mod.session_factory() as db:
        row = db.get(Job, second["id"])
        real_save = J._save

        def spy(session, job, **changes):
            if "progress" in changes:
                phases.append(changes["progress"]["phase"])
            real_save(session, job, **changes)

        monkeypatch.setattr(J, "_save", spy)
        J.handle_job(row, db)
    assert phases == ["loading", "out_of_time", "tests", "saving", "done"]
    with sess_mod.session_factory() as db:
        assert db.get(Job, second["id"]).payload["result"]["report_id"] == rid
        assert db.get(ValidationReport, rid).results is not None


def test_a_failed_or_stale_job_is_shown_with_its_code(world: World, monkeypatch) -> None:
    w = world
    _setup(w, classes=3)
    rid = _create(w)["id"]
    failed = _run(w, rid)
    assert failed.status_code == 422 and failed.json()["code"] == "valreport_needs_two_classes"
    shown = w.client.get(f"/api/v1/validation-reports/{rid}", headers=w.h("viewer")).json()["job"]
    assert shown["status"] == "failed" and shown["error"]["code"] == "valreport_needs_two_classes"

    from pycaret_server.db import Job
    from pycaret_server.db import session as sess_mod
    from pycaret_server.valreport import jobs as J

    monkeypatch.setattr(J, "submit", lambda job_id: None)
    queued = w.client.post(f"/api/v1/validation-reports/{rid}/run", headers=w.h("editor")).json()
    with sess_mod.session_factory() as db:
        db.get(Job, queued["id"]).updated_at = datetime.now(UTC) - timedelta(days=3)
        db.commit()
    stale = w.client.get(f"/api/v1/validation-report-jobs/{queued['id']}", headers=w.h("viewer")).json()
    assert stale["status"] == "failed" and stale["error"]["code"] == "valreport_job_stale"
    # A stale job does not block a new run.
    assert w.client.post(f"/api/v1/validation-reports/{rid}/run", headers=w.h("editor")).status_code == 202


def test_an_unexpected_failure_gets_a_coded_error(world: World, monkeypatch) -> None:
    w = world
    _setup(w)
    from pycaret_server.valreport import compute as C

    def boom(*a, **k):
        raise RuntimeError("disk full")

    monkeypatch.setattr(C, "validation_results", boom)
    rid = _create(w)["id"]
    r = _run(w, rid)
    assert r.status_code == 422 and r.json()["code"] == "valreport_job_failed"
    assert "RuntimeError" in r.json()["params"]["reason"]


def test_monitoring_now_is_a_job_one_per_deployment(world: World, monkeypatch) -> None:
    w = world
    _setup(w)
    from pycaret_server import notifications
    from pycaret_server.valreport import jobs as J

    monkeypatch.setattr(notifications, "notify_validation_monitoring", lambda db, payload: {})
    dep = _dep(w)
    _live(w, dep, _frame(n=300, seed=15).drop(columns=["yr"]))
    monkeypatch.setattr(J, "submit", lambda job_id: None)
    url = f"/api/v1/deployments/{dep}/validation-monitoring/run"
    first = w.client.post(url, headers=w.h("admin"))
    assert first.status_code == 202 and first.json()["mode"] == "monitoring"
    busy = w.client.post(url, headers=w.h("admin"))
    assert busy.status_code == 409 and busy.json()["code"] == "valreport_already_running"
    listed = w.client.get(f"/api/v1/deployments/{dep}/validation-reports", headers=w.h("viewer")).json()
    assert listed["monitoring_job"]["id"] == first.json()["id"]
    job_url = f"/api/v1/validation-report-jobs/{first.json()['id']}"
    assert w.client.get(job_url, headers=w.h("viewer")).status_code == 200
    assert w.client.post(f"{job_url}/cancel", headers=w.h("editor")).status_code == 403
    assert w.client.post(f"{job_url}/cancel", headers=w.h("admin")).json()["status"] == "cancelled"
