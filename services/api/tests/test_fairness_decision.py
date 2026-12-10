"""Fairness at the decision: CI-aware flags by hand, test-only columns, custom groups, API, monitor."""

from __future__ import annotations

import io
from datetime import UTC, datetime, timedelta

import joblib
import numpy as np
import pandas as pd
import pytest
from _project_world import World, client, make_world  # noqa: F401
from test_fairness import _fit, _frame

from pycaret_server.fairness import decision_level as D


def _labels(spec: dict[str, tuple[int, int]]):
    """``{group: (n, approved)}`` -> labels and favourable-decision arrays."""
    g, fav = [], []
    for name, (n, k) in spec.items():
        g += [name] * n
        fav += [True] * k + [False] * (n - k)
    return np.array(g, dtype=object), np.array(fav, dtype=bool)


# --------------------------------------------------------------- pure arithmetic


def test_wilson_and_newcombe_known_values():
    lo, hi = D.wilson(50, 100)
    assert (lo, hi) == pytest.approx((0.4038, 0.5962), abs=1e-3)
    assert D.wilson(0, 0) is None
    d, lo, hi = D.newcombe(60, 100, 40, 100)
    assert d == pytest.approx(0.2) and lo > 0 > -1 and hi > d > lo


def test_adverse_impact_ratio_flag_when_the_ci_excludes_parity():
    g, fav = _labels({"A": (100, 60), "B": (100, 40)})  # AIR 0.667
    res = D.decision_metrics(g, fav, min_rows=30)
    rows = {r["value"]: r for r in res["groups"]}
    assert res["reference_group"] == "A" and res["reference_rule"] == "highest_approval_rate"
    assert rows["A"]["approval_rate"] == 0.6 and rows["B"]["approval_rate"] == 0.4
    assert rows["B"]["air"] == pytest.approx(0.6667, abs=1e-3)
    assert rows["B"]["four_fifths_point"] is False and rows["B"]["status"] == "flag"
    assert rows["B"]["air_ci"][1] < 1.0
    assert rows["B"]["approval_difference"] == pytest.approx(-0.2)
    assert res["summary"]["status"] == "flag" and res["summary"]["min_air_group"] == "B"
    assert [f["measure"] for f in res["summary"]["flags"]] == ["adverse_impact_ratio"]


def test_small_samples_are_inconclusive_not_flagged():
    g, fav = _labels({"A": (40, 24), "B": (40, 18)})  # AIR 0.75: past 0.8 but noisy
    res = D.decision_metrics(g, fav, min_rows=30)
    b = next(r for r in res["groups"] if r["value"] == "B")
    assert b["air"] == pytest.approx(0.75) and b["four_fifths_point"] is False
    assert b["air_ci"][1] > 1.0 and b["status"] == "inconclusive"
    assert res["summary"]["status"] == "inconclusive" and res["summary"]["flags"] == []


def test_groups_under_the_minimum_are_never_compared():
    g, fav = _labels({"A": (100, 60), "B": (20, 2)})
    res = D.decision_metrics(g, fav, min_rows=30)
    b = next(r for r in res["groups"] if r["value"] == "B")
    assert b["small"] and b["status"] == "insufficient" and b["air"] is None
    assert res["summary"]["flags"] == [] and res["summary"]["groups_compared"] == 1


def test_four_fifths_boundary_is_ok():
    g, fav = _labels({"A": (500, 250), "B": (500, 200)})  # AIR exactly 0.80
    b = next(r for r in D.decision_metrics(g, fav)["groups"] if r["value"] == "B")
    assert b["air"] == 0.8 and b["status"] == "ok"


def test_chosen_reference_group():
    g, fav = _labels({"A": (100, 60), "B": (100, 40)})
    res = D.decision_metrics(g, fav, reference_group="B")
    assert res["reference_group"] == "B" and res["reference_rule"] == "chosen"
    a = next(r for r in res["groups"] if r["value"] == "A")
    assert a["air"] == pytest.approx(1.5) and a["status"] == "ok"


def test_error_rate_parity_by_hand():
    # A: 50 should-approve, 45 approved (TPR .90); 50 should-deny, 5 approved (FPR .10)
    # B: 50 should-approve, 30 approved (TPR .60); 50 should-deny, 5 approved (FPR .10)
    g = np.array(["A"] * 100 + ["B"] * 100, dtype=object)
    true = np.array(([True] * 50 + [False] * 50) * 2)
    pred = np.concatenate(
        [[True] * 45 + [False] * 5 + [True] * 5 + [False] * 45, [True] * 30 + [False] * 20 + [True] * 5 + [False] * 45]
    )
    res = D.decision_metrics_known(g, pred, true, np.ones(200, dtype=bool))
    rows = {r["value"]: r for r in res["groups"]}
    assert rows["A"]["labelled"]["tpr"] == 0.9 and rows["A"]["labelled"]["fnr"] == pytest.approx(0.1)
    assert rows["B"]["labelled"]["tpr"] == 0.6 and rows["B"]["labelled"]["fnr"] == pytest.approx(0.4)
    assert rows["B"]["labelled"]["eo_gap"] == pytest.approx(0.3) and rows["B"]["labelled"]["eo_status"] == "flag"
    assert rows["B"]["labelled"]["fpr_gap"] == 0.0 and rows["B"]["labelled"]["fpr_status"] == "ok"
    assert res["summary"]["equal_opportunity_difference"] == pytest.approx(0.3)
    assert any(f["measure"] == "equal_opportunity_difference" and f["group"] == "B" for f in res["summary"]["flags"])


def test_error_cells_under_ten_rows_are_insufficient():
    g = np.array(["A"] * 60 + ["B"] * 60, dtype=object)
    true = np.array([True] * 55 + [False] * 5 + [True] * 55 + [False] * 5)  # only 5 should-deny each
    pred = true.copy()
    res = D.decision_metrics_known(g, pred, true, np.ones(120, dtype=bool))
    for r in res["groups"]:
        assert r["labelled"]["fpr_status"] == "insufficient" and r["labelled"]["eo_status"] in ("reference", "ok")


def test_unknown_outcomes_are_left_out_of_error_rates():
    g = np.array(["A"] * 60 + ["B"] * 60, dtype=object)
    fav = np.ones(120, dtype=bool)
    true = np.ones(120, dtype=bool)
    known = np.array([True] * 30 + [False] * 30 + [True] * 60)
    res = D.decision_metrics_known(g, fav, true, known)
    a = next(r for r in res["groups"] if r["value"] == "A")
    assert a["n"] == 60 and a["labelled"]["n"] == 30


def test_custom_groups_first_match_wins_and_validation():
    df = pd.DataFrame({"sex": ["F", "F", "M", "M", None], "age": [20, 40, 20, 40, 30]})
    attr = {
        "name": "young_women",
        "groups": [
            {"label": "young women", "all": [{"column": "sex", "op": "eq", "value": "F"}, {"column": "age", "op": "lt", "value": 30}]},
            {"label": "women", "all": [{"column": "sex", "op": "eq", "value": "F"}]},
            {"label": "over 35", "all": [{"column": "age", "op": "ge", "value": 35}]},
            {"label": "set", "all": [{"column": "sex", "op": "in", "value": ["M"]}]},
        ],
    }
    assert D.validate_custom_groups([attr], {"sex", "age"}) is None
    assert list(D.custom_labels(df, attr)) == ["young women", "women", "set", "over 35", D.OTHER]
    assert "unknown column" in D.validate_custom_groups([attr], {"sex"})
    bad = {"name": "x", "groups": [{"label": "g", "all": [{"column": "sex", "op": "like", "value": 1}]}]}
    assert "operator" in D.validate_custom_groups([bad], {"sex"})
    assert D.validate_custom_groups([{"name": "", "groups": []}], set())


# ------------------------------------------------------------------------ API


@pytest.fixture
def world(client) -> World:  # noqa: F811
    return make_world(client)


def _ext_frame(df: pd.DataFrame) -> pd.DataFrame:
    return df[["cid", "sex", "age"]].copy()


def _setup(w: World, monkeypatch, *, dup_ids: bool = False, with_sex_in_data: bool = False) -> pd.DataFrame:
    """A run whose dataset has an id column but NO protected columns; they live in a test-only source."""
    from pycaret_server.api import plots
    from pycaret_server.db import Run, Trial
    from pycaret_server.db import session as sess_mod
    from pycaret_server.storage import get_object_store

    full = _frame(1200).drop(columns=["yr"])
    full["cid"] = [f"c{i}" for i in range(len(full))]
    data = full.copy() if with_sex_in_data else full.drop(columns=["sex", "age"])
    buf = io.BytesIO()
    joblib.dump(_fit(full, "classification"), buf)
    stored = get_object_store().put_bytes("t/fair2.pkl", buf.getvalue())
    with sess_mod.session_factory() as db:
        run = db.get(Run, w.run)
        run.snapshot = {
            "task": "classification",
            "target": "y",
            "setup_params": {"fold": 5, "train_size": 0.7, "session_id": 1},
            "data_inline": data.to_dict(orient="records"),
            "data_inline_rows": len(data),
        }
        t = db.get(Trial, w.trial)
        t.stored_path, t.name = stored, "Modelo"
        t.explain = {"status": "ok", "importance": []}
        db.commit()
    ext = _ext_frame(full)
    if dup_ids:
        ext = pd.concat([ext, ext.iloc[:1]], ignore_index=True)
    real = plots._load_dataset_frame

    def fake(snap, db, *, workspace_id=None):
        if snap.get("data_source_id") == "ds-ext":
            return ext.copy()
        return real(snap, db, workspace_id=workspace_id)

    monkeypatch.setattr(plots, "_load_dataset_frame", fake)
    return full


def _url(w: World, tail: str) -> str:
    return f"/api/v1/runs/{w.run}/trials/{w.trial}/fairness/{tail}"


TEST_ONLY = {"data_source_id": "ds-ext", "id_column": "cid", "columns": ["sex", "age"]}


def _post(w: World, body: dict, who: str = "editor"):
    return w.client.post(_url(w, "decision"), json=body, headers=w.h(who))


def test_api_decision_with_test_only_columns_joined_by_id(world: World, monkeypatch) -> None:
    _setup(world, monkeypatch)
    r = _post(world, {"columns": [{"column": "sex"}, {"column": "age"}], "test_only": TEST_ONLY, "positive_class": "yes", "favourable": "no"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["schema"] == "mymlflow.fairness.decision" and body["rows_scored"] == 360
    assert body["test_only"]["match_rate"] == 1.0 and body["test_only"]["matched_rows"] == 360
    assert body["cutoff"]["source"] == "model_default" and body["favourable"] == "no"
    sex = next(a for a in body["attributes"] if a["column"] == "sex")
    assert sex["kind"] == "test_only" and sex["is_model_input"] is False
    assert {g["value"] for g in sex["groups"]} == {"F", "M"} and sum(g["n"] for g in sex["groups"]) == 360
    labelled = [g["labelled"] for g in sex["groups"]]
    assert all(lab and lab["n"] == g["n"] for lab, g in zip(labelled, sex["groups"], strict=True))
    age = next(a for a in body["attributes"] if a["column"] == "age")
    assert age["grouping"]["kind"] == "age_bands"
    assert body["status"] in ("ok", "inconclusive", "flag")
    assert body["mitigations"] == [] or all(m["kind"] in {"review_cutoff", "check_labels", "human_review", "collect_more_data"} for m in body["mitigations"])
    got = world.client.get(_url(world, "decision"), headers=world.h("viewer")).json()
    assert got["analysis"]["computed_at"] == body["computed_at"] and got["four_fifths_limit"] == 0.8
    assert got["classes"] == ["no", "yes"] and got["default_positive_class"] == "yes"
    assert "seg" in {c["column"] for c in got["candidates"]} and "sex" not in {c["column"] for c in got["candidates"]}


def test_api_cutoff_changes_the_approval_rate_and_source_is_recorded(world: World, monkeypatch) -> None:
    _setup(world, monkeypatch)
    cols = {"columns": [{"column": "sex"}], "test_only": TEST_ONLY, "positive_class": "yes"}
    low = _post(world, {**cols, "threshold": 0.2}).json()
    high = _post(world, {**cols, "threshold": 0.9}).json()
    assert low["cutoff"] == {"source": "explicit", "threshold": 0.2}
    rate = lambda b: sum(g["approved"] for g in b["attributes"][0]["groups"]) / b["rows_scored"]  # noqa: E731
    assert rate(low) > rate(high)  # favourable "yes" = the positive class: a low cut-off says yes more often
    # a saved decision threshold is used when nothing else is given
    from pycaret_server.db import Run, TrialDecision
    from pycaret_server.db import session as sess_mod

    with sess_mod.session_factory() as db:
        run = db.get(Run, world.run)
        db.add(TrialDecision(trial_id=world.trial, run_id=world.run, workspace_id=world.ws, positive_class="yes",
                             currency="USD", threshold=0.3, values={}, summary={}))
        assert run is not None
        db.commit()
    saved = _post(world, cols).json()
    assert saved["cutoff"] == {"source": "saved_decision", "threshold": 0.3}


def test_api_custom_groups_and_summary(world: World, monkeypatch) -> None:
    _setup(world, monkeypatch)
    s0 = world.client.get(_url(world, "summary"), headers=world.h("viewer")).json()
    assert s0["schema"] == "mymlflow.fairness.summary" and s0["schema_version"] == 1
    assert s0["status"] == "not_assessed" and s0["assessments"]["decision_level"] is None and s0["flags"] == []
    custom = [{"name": "young women", "groups": [{"label": "young women", "all": [
        {"column": "sex", "op": "eq", "value": "F"}, {"column": "age", "op": "lt", "value": 35}]}]}]
    r = _post(world, {"custom_groups": custom, "test_only": TEST_ONLY, "positive_class": "yes", "threshold": 0.5})
    assert r.status_code == 200, r.text
    attr = r.json()["attributes"][0]
    assert attr["kind"] == "custom" and {g["value"] for g in attr["groups"]} <= {"young women", D.OTHER}
    s = world.client.get(_url(world, "summary"), headers=world.h("viewer")).json()
    dl = s["assessments"]["decision_level"]
    assert dl["cutoff"] == {"source": "explicit", "threshold": 0.5} and dl["test_only"]["columns"] == ["sex", "age"]
    assert dl["attributes"][0]["column"] == "young women" and s["assessments"]["group_parity"] is None
    assert s["status"] == dl["status"] and set(s["limitations"]) >= {"screening_not_legal_determination"}
    assert s["model"]["trial_id"] == world.trial


def test_api_groups_preview_counts_rows_and_validates(world: World, monkeypatch) -> None:
    _setup(world, monkeypatch)
    custom = [{"name": "young women", "groups": [{"label": "young women", "all": [
        {"column": "sex", "op": "eq", "value": "F"}, {"column": "age", "op": "lt", "value": 35}]}]}]
    url = _url(world, "groups-preview")
    r = world.client.post(url, json={"custom_groups": custom, "test_only": TEST_ONLY}, headers=world.h("viewer"))
    assert r.status_code == 200, r.text
    attr = r.json()["attributes"][0]
    assert attr["name"] == "young women" and [g["label"] for g in attr["groups"]] == ["young women", D.OTHER]
    assert sum(g["n"] for g in attr["groups"]) == attr["rows"] > 0
    bad = [{"name": "g", "groups": [{"label": "x", "all": [{"column": "ghost", "op": "eq", "value": 1}]}]}]
    r = world.client.post(url, json={"custom_groups": bad, "test_only": TEST_ONLY}, headers=world.h("viewer"))
    assert r.status_code == 400 and r.json()["code"] == "fairness_custom_group_invalid"
    assert world.client.post(url, json={"custom_groups": custom}).status_code == 401


def test_api_errors(world: World, monkeypatch) -> None:
    _setup(world, monkeypatch)
    ok = {"columns": [{"column": "sex"}], "test_only": TEST_ONLY, "positive_class": "yes"}
    r = _post(world, {**ok, "test_only": {**TEST_ONLY, "data_source_id": "nope"}})
    assert r.status_code == 404 and r.json()["code"] == "fairness_test_only_not_found"
    r = _post(world, {**ok, "test_only": {**TEST_ONLY, "columns": ["ghost"]}})
    assert r.status_code == 400 and r.json()["code"] == "fairness_test_only_column_missing"
    r = _post(world, {"columns": [{"column": "ghost"}], "test_only": TEST_ONLY})
    assert r.json()["code"] == "unknown_column_column"
    assert _post(world, {"columns": [{"column": "y"}]}).json()["code"] == "fairness_column_cannot_be_the_target"
    assert _post(world, {"columns": []}).json()["code"] == "fairness_monitor_needs_columns"
    bad = [{"name": "g", "groups": [{"label": "x", "all": [{"column": "ghost", "op": "eq", "value": 1}]}]}]
    r = _post(world, {"custom_groups": bad, "test_only": TEST_ONLY})
    assert r.status_code == 400 and r.json()["code"] == "fairness_custom_group_invalid"
    assert _post(world, {**ok, "positive_class": "maybe"}).json()["code"] == "fairness_unknown_class"
    assert _post(world, ok, "viewer").status_code == 403
    assert world.client.get(_url(world, "summary")).status_code == 401


def test_api_duplicate_ids_and_name_clash_are_refused(world: World, monkeypatch) -> None:
    _setup(world, monkeypatch, dup_ids=True)
    r = _post(world, {"columns": [{"column": "sex"}], "test_only": TEST_ONLY, "positive_class": "yes"})
    assert r.status_code == 400 and r.json()["code"] == "fairness_test_only_duplicate_ids"


def test_api_test_only_column_clashing_with_a_dataset_column_is_refused(world: World, monkeypatch) -> None:
    _setup(world, monkeypatch, with_sex_in_data=True)
    r = _post(world, {"columns": [{"column": "sex"}], "test_only": TEST_ONLY, "positive_class": "yes"})
    assert r.status_code == 400 and r.json()["code"] == "fairness_test_only_column_clash"


def test_regression_model_is_refused(world: World, monkeypatch) -> None:
    _setup(world, monkeypatch)
    from pycaret_server.db import Run
    from pycaret_server.db import session as sess_mod

    with sess_mod.session_factory() as db:
        run = db.get(Run, world.run)
        snap = dict(run.snapshot)
        snap["task"] = "regression"
        run.snapshot = snap
        db.commit()
    r = _post(world, {"columns": [{"column": "seg"}]})
    assert r.status_code == 422 and r.json()["code"] in ("fairness_needs_yes_no_model", "fairness_not_available_for_task")


# -------------------------------------------------------------------- monitor


def _seed_deployment(w: World, rows: int = 400):
    """A deployment with an action rule and ``rows`` scored decisions (F approved 70%, M 40%)."""
    from test_batch_predictions import _make_deployment

    from pycaret_server.db import Deployment, PredictionOutcome, ScoredRow
    from pycaret_server.db import session as sess_mod

    dep = _make_deployment(w.ws)
    rng = np.random.RandomState(5)
    with sess_mod.session_factory() as db:
        d = db.get(Deployment, dep)
        d.trial_id = w.trial
        d.decision_rule = {"trial_id": w.trial, "positive_class": "yes", "threshold": 0.5}
        when = datetime.now(UTC) - timedelta(days=2)
        for i in range(rows):
            female = i % 2 == 0
            approve = rng.rand() < (0.7 if female else 0.4)
            db.add(ScoredRow(deployment_id=dep, workspace_id=w.ws, source="batch", source_id="b1", id_key="cid",
                             business_id=f"c{i}", predicted="yes" if approve else "no", score=None,
                             decision="yes" if approve else "no", control=False, trial_id=w.trial, scored_at=when))
            # real outcome: "yes" means the person turned out to be good (same for both groups)
            good = rng.rand() < 0.6
            db.add(PredictionOutcome(deployment_id=dep, workspace_id=w.ws, business_id=f"c{i}",
                                     value="yes" if good else "no", observed_at=when))
        db.commit()
    return dep


def _ext_for_monitor(rows: int = 400) -> pd.DataFrame:
    return pd.DataFrame({"cid": [f"c{i}" for i in range(rows)], "sex": ["F" if i % 2 == 0 else "M" for i in range(rows)]})


MON_BODY = {
    "interval_seconds": 86400,
    "columns": [{"column": "sex"}],
    "test_only": {"data_source_id": "ds-ext", "id_column": "cid", "columns": ["sex"]},
    "favourable": "yes",
    "min_rows": 100,
}


def test_monitor_setup_check_alert_and_history(world: World, monkeypatch) -> None:
    from pycaret_server.api import plots

    ext = _ext_for_monitor()
    real = plots._load_dataset_frame
    monkeypatch.setattr(
        plots, "_load_dataset_frame",
        lambda snap, db, *, workspace_id=None: ext.copy() if snap.get("data_source_id") == "ds-ext" else real(snap, db, workspace_id=workspace_id),
    )
    fired: list[tuple[str, dict]] = []
    from pycaret_server import notifications

    monkeypatch.setattr(notifications, "_fire_webhook", lambda ev, payload: fired.append((ev, payload)) or "queued")
    dep = _seed_deployment(world)
    base = f"/api/v1/deployments/{dep}"
    # nothing configured yet
    r = world.client.get(f"{base}/fairness-monitor", headers=world.h("editor"))
    assert r.status_code == 200 and r.json()["enabled"] is False and r.json()["has_decision_rule"] is True
    assert world.client.post(f"{base}/fairness-check", headers=world.h("admin")).json()["code"] == "fairness_monitor_needs_columns"
    # an editor cannot configure it; an admin can
    assert world.client.put(f"{base}/fairness-monitor", json=MON_BODY, headers=world.h("viewer")).status_code == 403
    bad = world.client.put(f"{base}/fairness-monitor", json={**MON_BODY, "columns": []}, headers=world.h("admin"))
    assert bad.status_code == 400 and bad.json()["code"] == "fairness_monitor_needs_columns"
    r = world.client.put(f"{base}/fairness-monitor", json=MON_BODY, headers=world.h("admin"))
    assert r.status_code == 200, r.text
    assert r.json()["enabled"] is True and r.json()["interval_seconds"] == 86400
    sid = r.json()["schedule_id"]
    # the schedule is a normal scheduled job of kind fairness_check
    from pycaret_server.db import ScheduledJob
    from pycaret_server.db import session as sess_mod
    from pycaret_server.scheduler import JOB_HANDLERS

    with sess_mod.session_factory() as db:
        assert db.get(ScheduledJob, sid).kind == "fairness_check"
    assert "fairness_check" in JOB_HANDLERS
    # first check: F approved ~70%, M ~40% -> adverse impact flag, announced once
    c1 = world.client.post(f"{base}/fairness-check", headers=world.h("admin"))
    assert c1.status_code == 200, c1.text
    j = c1.json()
    assert j["status"] == "flag" and j["source"] == "manual" and j["rows_scored"] == 400
    assert "adverse_impact_ratio" in {f["measure"] for f in j["flags"]}
    assert j["flags"][0]["measure"] == "adverse_impact_ratio" and j["flags"][0]["group"] == "M"
    assert len(j["new_flags"]) == len(j["flags"]) >= 1 and [e for e, _ in fired] == ["fairness.flag"]
    assert fired[0][1]["deployment_id"] == dep and fired[0][1]["new_flags"][0]["group"] == "M"
    assert j["summary"]["outcomes_known"] == 400 and j["summary"]["cutoff"]["threshold"] == 0.5
    assert j["summary"]["attributes"][0]["groups"][0]["labelled"] is not None
    # the same flag again is not announced again
    c2 = world.client.post(f"{base}/fairness-check", headers=world.h("admin")).json()
    assert c2["status"] == "flag" and c2["new_flags"] == [] and len(fired) == 1
    hist = world.client.get(f"{base}/fairness-checks", headers=world.h("viewer")).json()
    assert hist["total"] == 2 and "summary" not in hist["items"][0]
    # the model summary now carries the monitoring history and the flag
    s = world.client.get(f"/api/v1/runs/{world.run}/trials/{world.trial}/fairness/summary", headers=world.h("viewer")).json()
    assert s["assessments"]["monitoring"]["checks_stored"] == 2 and s["status"] == "flag"
    assert s["flags"][0]["assessment"] == "monitoring" and s["flags"][0]["group"] == "M"


def test_scheduler_handler_records_ok_and_skipped(world: World, monkeypatch) -> None:
    from pycaret_server.api import plots
    from pycaret_server.db import ScheduledJob
    from pycaret_server.db import session as sess_mod
    from pycaret_server.scheduler import run_fairness_check

    ext = _ext_for_monitor()
    real = plots._load_dataset_frame
    monkeypatch.setattr(
        plots, "_load_dataset_frame",
        lambda snap, db, *, workspace_id=None: ext.copy() if snap.get("data_source_id") == "ds-ext" else real(snap, db, workspace_id=workspace_id),
    )
    dep = _seed_deployment(world, rows=60)  # fewer than min_rows: nothing to check yet
    r = world.client.put(f"/api/v1/deployments/{dep}/fairness-monitor", json=MON_BODY, headers=world.h("admin"))
    sid = r.json()["schedule_id"]
    run_fairness_check(sid)
    with sess_mod.session_factory() as db:
        job = db.get(ScheduledJob, sid)
        assert job.last_status == "skipped" and "only 60 decisions" in job.last_error
    c = world.client.post(f"/api/v1/deployments/{dep}/fairness-check", headers=world.h("admin"))
    assert c.status_code == 422 and c.json()["code"] == "fairness_no_decision_data"
    assert world.client.get(f"/api/v1/deployments/{dep}/fairness-checks", headers=world.h("viewer")).json()["total"] == 0


def test_monitor_matches_ids_stored_hashed(world: World, monkeypatch) -> None:
    from pycaret_server.action_monitor import _hash_id
    from pycaret_server.db import ScoredRow
    from pycaret_server.db import session as sess_mod
    from pycaret_server import notifications
    from pycaret_server.fairness import monitor as MON

    monkeypatch.setattr(notifications, "_fire_webhook", lambda ev, payload: "queued")
    ext = _ext_for_monitor()
    dep = _seed_deployment(world, rows=200)
    with sess_mod.session_factory() as db:
        for r in db.query(ScoredRow).filter(ScoredRow.deployment_id == dep):
            r.business_id = _hash_id(r.business_id)
        db.commit()
    from pycaret_server.api import plots

    real = plots._load_dataset_frame
    monkeypatch.setattr(
        plots, "_load_dataset_frame",
        lambda snap, db, *, workspace_id=None: ext.copy() if snap.get("data_source_id") == "ds-ext" else real(snap, db, workspace_id=workspace_id),
    )
    with sess_mod.session_factory() as db:
        res = MON.run_check(db, dep, MON_BODY, source="manual")
        assert res.check is not None
        assert res.check.summary["test_only"]["match_rate"] == 1.0
        assert res.check.summary["outcomes_known"] == 200


def test_config_clamps_and_defaults() -> None:
    from pycaret_server.fairness import monitor as MON

    c = MON.config({"window_days": 9999, "min_rows": 1, "favourable": "maybe", "columns": [{"column": "a"}, 3]})
    assert c["window_days"] == 365 and c["min_rows"] == 20 and c["favourable"] == "yes" and len(c["columns"]) == 1
    assert MON.config(None)["window_days"] == 30
