"""Monitoring v2 routes on a really trained model: settings, windows, alerts, ground truth, scheduler."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from _monitor_kit import (
    base_cfg,
    day0,
    make_deployment,
    mixed_rows,
    monitor_url,
    place_logs,
    predict,
    predict_ok,
    put_monitor,
    rule,
    train,
)
from _project_world import World, client  # noqa: F401
from sqlalchemy import select

SLUG = "mon-dep"


@pytest.fixture
def world(client) -> World:  # noqa: F811
    return train(client)


def _session():
    from pycaret_server.db import session as sess_mod

    return sess_mod.session_factory()


def _jobs(dep: str) -> list:
    from pycaret_server.db import ScheduledJob

    with _session() as db:
        return list(
            db.scalars(
                select(ScheduledJob).where(
                    ScheduledJob.kind == "model_monitor", ScheduledJob.target_id == dep
                )
            ).all()
        )


def _iso_now() -> str:
    return datetime.now(UTC).isoformat()


def _gt_url(dep: str, tail: str = "") -> str:
    return f"/api/v1/deployments/{dep}/ground-truth{tail}"


def _code(r) -> str:
    return r.json()["code"]


# ------------------------------------------------------------------ settings


def test_get_defaults_and_catalog(world: World) -> None:
    dep = make_deployment(world, SLUG)
    c = world.client
    r = c.get(monitor_url(dep), headers=world.h("admin"))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["deployment_id"] == dep and body["configured"] is False
    cfg = body["config"]
    assert cfg["enabled"] is False and cfg["granularity"] == "day"
    assert cfg["lookback_windows"] == 30 and cfg["min_rows"] == 100 and cfg["min_labelled"] == 30
    assert cfg["baseline"] == {"kind": "training"} and cfg["rules"] == []
    assert cfg["explain_sample_rate"] == 0.0 and cfg["explain_max_per_day"] == 200
    assert body["task"] == "classification"
    metrics = {m["metric"]: m for m in body["catalog"]}
    for m in (
        "predictions", "error_rate", "positive_rate", "prediction_psi", "feature_psi_max",
        "label_coverage", "accuracy", "precision", "recall", "f1", "auc", "log_loss",
    ):  # fmt: skip
        assert m in metrics, m
    for m in ("mae", "rmse", "mape", "r2", "bias"):
        assert m not in metrics, m
    assert metrics["accuracy"]["needs_labels"] is True
    assert metrics["positive_rate"]["needs_labels"] is False
    lim = body["limits"]
    assert lim["max_segments"] == 3 and lim["max_custom_metrics"] == 10 and lim["max_rules"] == 20
    assert lim["max_lookback_windows"] == 90 and lim["max_label_delay_hours"] == 2160
    assert lim["max_explain_sample_rate"] == 0.2 and lim["max_explain_per_day"] == 2000
    assert lim["max_logs_per_window"] == 5000 and lim["ground_truth_max_per_call"] == 5000
    assert lim["formula_max_length"] == 300
    assert body["baseline"] is None and body["schedule"] is None
    assert body["last_run_at"] is None and body["open_alerts"] == 0
    # Reading is for every member; strangers and anonymous callers are out.
    assert c.get(monitor_url(dep), headers=world.h("viewer")).status_code == 200
    assert c.get(monitor_url(dep), headers=world.h("wsviewer")).status_code == 200
    assert c.get(monitor_url(dep), headers=world.h("outsider")).status_code == 403
    assert c.get(monitor_url(dep)).status_code == 401
    r = c.get(monitor_url("no-such-deployment"), headers=world.h("admin"))
    assert r.status_code == 404 and _code(r) == "deployment_not_found"


def test_put_is_for_workspace_admins(world: World) -> None:
    dep = make_deployment(world, SLUG)
    for who in ("viewer", "wsviewer", "editor", "owner", "outsider"):
        r = put_monitor(world, dep, base_cfg(), who)
        assert r.status_code == 403, (who, r.status_code, r.text)
    assert world.client.put(monitor_url(dep), json=base_cfg()).status_code == 401
    assert world.client.get(monitor_url(dep), headers=world.h("admin")).json()["configured"] is False
    r = put_monitor(world, dep, base_cfg(), "wsadmin")
    assert r.status_code == 200, r.text
    r = put_monitor(world, dep, base_cfg(min_rows=20), "admin")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["configured"] is True and body["config"]["enabled"] is True
    assert body["config"]["min_rows"] == 20 and body["task"] == "classification"
    again = world.client.get(monitor_url(dep), headers=world.h("viewer")).json()
    assert again["config"] == body["config"]


def test_put_validation_codes(world: World) -> None:
    dep = make_deployment(world, SLUG)
    four = ["income", "debt", "age", "region"]
    cases = [
        ({"bogus": 1}, "monitor_config_unknown_key"),
        ({"granularity": "minute"}, "monitor_config_out_of_range"),
        ({"min_rows": 5}, "monitor_config_out_of_range"),
        ({"lookback_windows": 91}, "monitor_config_out_of_range"),
        ({"explain_sample_rate": 0.5}, "monitor_config_out_of_range"),
        ({"segments": four}, "monitor_too_many_segments"),
        ({"segments": ["ghost"]}, "monitor_unknown_column"),
        ({"baseline": {"kind": "reference_window"}}, "monitor_baseline_invalid"),
        ({"custom_metrics": [{"name": "x", "formula": "1 +"}]}, "monitor_formula_syntax"),
        (
            {"custom_metrics": [{"name": "x", "formula": "foo(1)"}]},
            "monitor_formula_unknown_function",
        ),
        ({"custom_metrics": [{"name": "1bad", "formula": "1"}]}, "monitor_custom_metric_name"),
        (
            {"custom_metrics": [{"name": f"m{i}", "formula": "1"} for i in range(11)]},
            "monitor_too_many_custom_metrics",
        ),
        ({"rules": [rule(metric="mae")]}, "monitor_rule_metric_wrong_task"),
        ({"rules": [rule(metric="zzz")]}, "monitor_rule_unknown_metric"),
        ({"rules": [rule(recovery_threshold=0.7)]}, "monitor_rule_recovery_side"),
        ({"rules": [rule(comparator="lt", recovery_threshold=0.3)]}, "monitor_rule_recovery_side"),
        ({"rules": [rule(comparator="near")]}, "monitor_rule_invalid"),
        ({"rules": [rule(threshold="high")]}, "monitor_rule_invalid"),
        ({"rules": [rule(name="")]}, "monitor_rule_invalid"),
        ({"rules": [rule(channels=[{"kind": "pigeon"}])]}, "monitor_rule_invalid"),
        ({"rules": [rule() for _ in range(21)]}, "monitor_too_many_rules"),
    ]
    for extra, code in cases:
        r = put_monitor(world, dep, base_cfg(**extra))
        assert r.status_code == 422, (code, r.status_code, r.text)
        assert _code(r) == code, (code, r.text)
    # Nothing was saved by the refused calls.
    assert world.client.get(monitor_url(dep), headers=world.h("admin")).json()["configured"] is False


def test_put_normalises_rules_and_custom_metrics(world: World) -> None:
    dep = make_deployment(world, SLUG)
    cfg = base_cfg(
        custom_metrics=[{"name": "ratio", "formula": "positive_rate * 2"}],
        rules=[rule(metric="custom:ratio", threshold=1)],
        segments=["region"],
    )
    r = put_monitor(world, dep, cfg)
    assert r.status_code == 200, r.text
    body = r.json()
    saved = body["config"]["rules"][0]
    assert len(saved["id"]) == 12 and saved["threshold"] == 1.0
    assert saved["breach_windows"] == 2 and saved["clear_windows"] == 2
    assert saved["channels"] == [] and saved["retrain"] is False and saved["enabled"] is True
    assert saved["recovery_threshold"] is None
    assert body["config"]["segments"] == ["region"]
    assert {"metric": "custom:ratio", "family": "custom", "needs_labels": False} in body["catalog"]


def test_saving_enabled_schedules_the_job_and_disabling_stops_it(world: World) -> None:
    dep = make_deployment(world, SLUG)
    assert _jobs(dep) == []
    r = put_monitor(world, dep, base_cfg(enabled=False))
    assert r.status_code == 200 and _jobs(dep) == [] and r.json()["schedule"] is None
    r = put_monitor(world, dep, base_cfg(granularity="day"), "wsadmin")
    assert r.status_code == 200, r.text
    (job,) = _jobs(dep)
    assert job.schedule == {"interval_seconds": 3 * 3600} and job.enabled is True
    assert job.workspace_id == world.ws
    assert r.json()["schedule"] == {"id": job.id, "enabled": True, "interval_seconds": 10800}
    for gran, secs in (("hour", 3600), ("week", 12 * 3600)):
        put_monitor(world, dep, base_cfg(granularity=gran))
        (again,) = _jobs(dep)
        assert again.id == job.id and again.schedule == {"interval_seconds": secs}
    r = put_monitor(world, dep, base_cfg(enabled=False))
    assert r.status_code == 200
    (off,) = _jobs(dep)
    assert off.enabled is False and r.json()["schedule"]["enabled"] is False


def test_run_needs_settings_and_a_writer(world: World) -> None:
    dep = make_deployment(world, SLUG)
    c = world.client
    r = c.post(monitor_url(dep, "/run"), headers=world.h("admin"))
    assert r.status_code == 409 and _code(r) == "monitor_not_configured"
    r = c.post(monitor_url(dep, "/run"), headers=world.h("wsviewer"))
    assert r.status_code == 403
    assert c.post(monitor_url(dep, "/run"), headers=world.h("outsider")).status_code == 403
    assert c.post(monitor_url(dep, "/run")).status_code == 401
    r = c.get(monitor_url(dep, "/windows"), headers=world.h("viewer"))
    assert r.status_code == 200 and r.json() == {"granularity": "day", "windows": []}
    r = c.get(monitor_url(dep, "/windows?granularity=minute"), headers=world.h("viewer"))
    assert r.status_code == 422 and _code(r) == "monitor_config_out_of_range"
    assert c.get(monitor_url(dep, "/alerts"), headers=world.h("viewer")).json() == {"alerts": []}


def test_run_is_rate_limited_per_user(world: World) -> None:
    from pycaret_server.config import get_settings

    dep = make_deployment(world, SLUG)
    assert put_monitor(world, dep, base_cfg()).status_code == 200
    get_settings().rate_limit_monitor_run = 1
    c = world.client
    assert c.post(monitor_url(dep, "/run"), headers=world.h("admin")).status_code == 200
    assert c.post(monitor_url(dep, "/run"), headers=world.h("admin")).status_code == 429
    assert c.post(monitor_url(dep, "/run"), headers=world.h("wsadmin")).status_code == 200


# ------------------------------------------------------------ prediction ids


def test_prediction_ids_are_validated(world: World) -> None:
    from pycaret_server.db import PredictionLog

    make_deployment(world, SLUG)
    rows = mixed_rows(1, 1)
    for bad in (["only-one"], ["a", "b", "c"], "ab", [["x"], "b"], [True, "b"], [{"k": 1}, "b"]):
        r = predict(world, SLUG, rows, prediction_ids=bad)
        assert r.status_code == 422, (bad, r.status_code, r.text)
        assert _code(r) == "prediction_ids_invalid", bad
    r = predict(world, SLUG, rows, prediction_ids=["x" * 201, "b"])
    assert r.status_code == 422 and _code(r) == "prediction_ids_invalid"
    r = predict(world, SLUG, rows, prediction_ids=["", "b"])
    assert r.status_code == 422 and _code(r) == "prediction_ids_invalid"
    with _session() as db:
        assert db.query(PredictionLog).count() == 0
    ok = predict_ok(world, SLUG, rows, prediction_ids=[None, 7])
    assert ok["prediction_ids"] == [None, "7"]
    assert "prediction_ids" not in predict_ok(world, SLUG, rows)
    with _session() as db:
        logs = db.scalars(select(PredictionLog).order_by(PredictionLog.created_at)).all()
        assert logs[0].meta == {"ids": [None, "7"]} and logs[1].meta is None


# -------------------------------------------------------------- ground truth


def test_ground_truth_input_checks_and_cap(world: World) -> None:
    from pycaret_server.config import get_settings

    dep = make_deployment(world, SLUG)
    c = world.client
    h = world.h("admin")
    for body in ({}, {"items": []}, {"items": "x"}, {"items": {"a": 1}}):
        r = c.post(_gt_url(dep), json=body, headers=h)
        assert r.status_code == 422 and _code(r) == "ground_truth_items_required", body
    get_settings().ground_truth_max_per_call = 3
    item = {"prediction_id": "p", "value": "yes", "observed_at": _iso_now()}
    r = c.post(_gt_url(dep), json={"items": [item] * 4}, headers=h)
    assert r.status_code == 413 and _code(r) == "ground_truth_too_many_items"
    assert r.json()["params"]["max"] == 3
    limits = c.get(monitor_url(dep), headers=h).json()["limits"]
    assert limits["ground_truth_max_per_call"] == 3
    r = c.post(_gt_url(dep), json={"items": [item] * 3}, headers=h)
    assert r.status_code == 200 and r.json()["accepted"] == 1  # same id three times: one answer
    # Read-only roles and strangers cannot send answers.
    assert c.post(_gt_url(dep), json={"items": [item]}, headers=world.h("wsviewer")).status_code == 403
    assert c.post(_gt_url(dep), json={"items": [item]}, headers=world.h("outsider")).status_code == 403
    assert c.post(_gt_url(dep), json={"items": [item]}).status_code == 401


def test_ground_truth_rejects_bad_items_by_index(world: World) -> None:
    dep = make_deployment(world, SLUG)
    ok = {"prediction_id": "a", "value": "yes", "observed_at": _iso_now()}
    items = [
        ok,
        {"value": "yes"},
        {"prediction_id": "b"},
        {"prediction_id": "c", "value": "x", "observed_at": "not-a-date"},
        "text",
        {"prediction_id": "d", "value": {"k": 1}},
        {"prediction_id": True, "value": "yes"},
        {"prediction_id": "e", "value": True, "observed_at": _iso_now()},
        {"prediction_id": 12, "value": 1.0, "observed_at": _iso_now()},
    ]
    r = world.client.post(_gt_url(dep), json={"items": items}, headers=world.h("admin"))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["rejected_indexes"] == [1, 2, 3, 4, 5, 6] and body["rejected"] == 6
    assert body["accepted"] == 3 and body["created"] == 3 and body["updated"] == 0
    from pycaret_server.db import MonitorGroundTruth

    with _session() as db:
        stored = {g.prediction_id: g.value for g in db.scalars(select(MonitorGroundTruth)).all()}
    assert stored == {"a": "yes", "e": "True", "12": "1"}


def test_ground_truth_second_answer_replaces_the_first(world: World) -> None:
    from pycaret_server.db import MonitorGroundTruth

    dep = make_deployment(world, SLUG)
    c, h = world.client, world.h("admin")
    when = _iso_now()

    def send(pairs):
        items = [{"prediction_id": p, "value": v, "observed_at": when} for p, v in pairs]
        r = c.post(_gt_url(dep), json={"items": items}, headers=h)
        assert r.status_code == 200, r.text
        return r.json()

    first = send([("a", "yes"), ("b", "no"), ("c", "yes")])
    assert (first["created"], first["updated"], first["accepted"]) == (3, 0, 3)
    second = send([("a", "no"), ("b", "no"), ("c", "yes"), ("d", "yes")])
    assert (second["created"], second["updated"], second["accepted"]) == (1, 3, 4)
    with _session() as db:
        stored = {g.prediction_id: g.value for g in db.scalars(select(MonitorGroundTruth)).all()}
    assert stored == {"a": "no", "b": "no", "c": "yes", "d": "yes"}
    s = c.get(_gt_url(dep, "/summary"), headers=world.h("viewer")).json()
    assert s["total"] == 4 and s["logged_calls"] == 0 and s["recent_windows"] == []
    assert s["last_received_at"] and s["id_format"] == "<request_id>:<row index>"
    assert c.get(_gt_url(dep, "/summary"), headers=world.h("outsider")).status_code == 403


def test_ground_truth_without_observed_at_is_accepted(world: World) -> None:
    # The docs say observed_at is optional. BUG (reported): api/model_monitor.py passes
    # observed_at=None to MonitorGroundTruth, whose column is NOT NULL (db/models.py), so
    # this call fails with an IntegrityError (500) instead of being accepted.
    dep = make_deployment(world, SLUG)
    r = world.client.post(
        _gt_url(dep), json={"items": [{"prediction_id": "a", "value": "yes"}]}, headers=world.h("admin")
    )
    assert r.status_code == 200, r.text
    assert r.json()["created"] == 1


# ------------------------------------------------- predictions -> windows


def test_predictions_become_windows_with_real_answers(world: World) -> None:
    from pycaret_server.db import MetricPoint

    dep = make_deployment(world, SLUG)
    c, h = world.client, world.h("admin")
    assert put_monitor(world, dep, base_cfg()).status_code == 200

    ids = [f"cust-{i}" for i in range(12)]
    a = predict_ok(world, SLUG, mixed_rows(6, 6), prediction_ids=ids)
    b = predict_ok(world, SLUG, mixed_rows(6, 6))
    assert a["prediction_ids"] == ids
    preds = [p["prediction"] for p in a["predictions"]]
    place_logs([a["request_id"]], 2)
    place_logs([b["request_id"]], 1)

    # Real answers: the caller's own ids for the first rows, "<request_id>:<i>" for the rest.
    wrong = {0, 1, 6}
    items = []
    for i, p in enumerate(preds):
        truth = ("no" if p == "yes" else "yes") if i in wrong else p
        pid = ids[i] if i < 6 else f"{a['request_id']}:{i}"
        items.append({"prediction_id": pid, "value": truth, "observed_at": _iso_now()})
    r = c.post(_gt_url(dep), json={"items": items}, headers=h)
    assert r.status_code == 200 and r.json()["created"] == 12, r.text

    r = c.post(monitor_url(dep, "/run"), headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "ok" and r.json()["computed"] >= 3, r.json()

    wins = c.get(monitor_url(dep, "/windows"), headers=world.h("viewer")).json()
    assert wins["granularity"] == "day"
    by_day = {w["window_start"][:10]: w for w in wins["windows"]}
    starts = [w["window_start"] for w in wins["windows"]]
    assert starts == sorted(starts)
    d2 = by_day[(day0() - timedelta(days=2)).date().isoformat()]
    d1 = by_day[(day0() - timedelta(days=1)).date().isoformat()]
    today = by_day[day0().date().isoformat()]

    assert d2["status"] == "closed" and d2["perf_status"] == "final"
    assert (d2["n_logs"], d2["n_rows"], d2["n_labelled"]) == (1, 12, 12)
    m = d2["metrics"]
    assert m["predictions"] == 12.0 and m["label_coverage"] == 1.0
    assert m["positive_rate"] == pytest.approx(sum(p == "yes" for p in preds) / 12)
    assert m["accuracy"] == pytest.approx(0.75)
    for k in ("precision", "recall", "f1", "auc", "log_loss"):
        assert k in m, k
    for k in ("dq_missing_rate", "dq_out_of_range_rate", "dq_new_category_rate"):
        assert k in m, k
    assert m["dq_schema_violation_rate"] == 0.0 and m["dq_missing_rate"] == 0.0
    assert d2["details"]["performance"]["status"] == "final"
    for k in ("prediction", "features", "schema", "segments"):
        assert k in d2["details"], k

    assert d1["status"] == "closed" and d1["perf_status"] == "none"
    assert d1["n_labelled"] == 0 and d1["metrics"]["label_coverage"] == 0.0
    assert "accuracy" not in d1["metrics"] and "positive_rate" in d1["metrics"]
    assert today["status"] == "open"

    # Closed windows are mirrored into the metric series; the open one is not.
    with _session() as db:
        pts = db.scalars(select(MetricPoint).where(MetricPoint.metric == "m2:accuracy")).all()
        assert len(pts) == 1 and pts[0].value == pytest.approx(0.75)
        assert pts[0].ts_bucket.date() == (day0() - timedelta(days=2)).date()
        assert db.scalars(select(MetricPoint).where(MetricPoint.metric == "m2:positive_rate")).all()
        today_pts = db.scalars(select(MetricPoint).where(MetricPoint.metric.like("m2:%"))).all()
        assert all(p.ts_bucket.date() < day0().date() for p in today_pts)

    # Listing options.
    slim = c.get(monitor_url(dep, "/windows?details=false&limit=2"), headers=h).json()["windows"]
    assert len(slim) == 2 and all("details" not in w for w in slim)
    assert c.get(monitor_url(dep, "/windows?granularity=week"), headers=h).json()["windows"] == []

    # Settings now show the baseline and the last run.
    mon = c.get(monitor_url(dep), headers=h).json()
    assert mon["last_status"] == "ok" and mon["last_error"] is None and mon["last_run_at"]
    assert mon["baseline"]["kind"] == "training" and mon["baseline"]["rows"] > 0
    assert mon["baseline"]["fallback"] is False

    summary = c.get(_gt_url(dep, "/summary"), headers=h).json()
    assert summary["total"] == 12 and summary["logged_calls"] == 2
    row = next(x for x in summary["recent_windows"] if x["n_labelled"] == 12)
    assert row["label_coverage"] == 1.0 and row["perf_status"] == "final"

    # Running again keeps the closed window as it was.
    r = c.post(monitor_url(dep, "/run?rebuild_baseline=true"), headers=h)
    assert r.status_code == 200 and r.json()["status"] == "ok"
    d2b = {
        w["window_start"][:10]: w for w in c.get(monitor_url(dep, "/windows"), headers=h).json()["windows"]
    }[d2["window_start"][:10]]
    assert d2b["metrics"]["accuracy"] == pytest.approx(0.75)


def test_windows_wait_for_the_label_delay(world: World) -> None:
    dep = make_deployment(world, SLUG)
    c, h = world.client, world.h("admin")
    cfg = base_cfg(label_delay_hours=48, rules=[rule(metric="accuracy", comparator="lt", threshold=0.99, breach_windows=1)])
    assert put_monitor(world, dep, cfg).status_code == 200
    a = predict_ok(world, SLUG, mixed_rows(6, 6))
    place_logs([a["request_id"]], 1)
    items = [
        {
            "prediction_id": f"{a['request_id']}:{i}",
            "value": "no" if p["prediction"] == "yes" else "yes",
            "observed_at": _iso_now(),
        }
        for i, p in enumerate(a["predictions"])
    ]
    assert c.post(_gt_url(dep), json={"items": items}, headers=h).status_code == 200
    assert c.post(monitor_url(dep, "/run"), headers=h).json()["status"] == "ok"
    day = (day0() - timedelta(days=1)).date().isoformat()
    w = next(x for x in c.get(monitor_url(dep, "/windows"), headers=h).json()["windows"] if x["window_start"][:10] == day)
    assert w["perf_status"] == "provisional" and w["metrics"]["accuracy"] == 0.0
    assert c.get(monitor_url(dep, "/alerts"), headers=h).json()["alerts"] == []
    # Once the delay is shortened the window is final and the rule can judge it.
    assert put_monitor(world, dep, {**cfg, "label_delay_hours": 0}).status_code == 200
    r = c.post(monitor_url(dep, "/run"), headers=h)
    assert r.json()["status"] == "ok" and r.json()["alerts_opened"] == 1, r.json()
    w = next(x for x in c.get(monitor_url(dep, "/windows"), headers=h).json()["windows"] if x["window_start"][:10] == day)
    assert w["perf_status"] == "final"


# ------------------------------------------------------------ validate-formula


def test_validate_formula(world: World) -> None:
    dep = make_deployment(world, SLUG)
    c = world.client

    def check(formula, who="viewer"):
        return c.post(monitor_url(dep, "/validate-formula"), json={"formula": formula}, headers=world.h(who))

    r = check("rate(income > 50) * positive_rate")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["ok"] is True and body["metrics"] == ["positive_rate"] and body["columns"] == ["income"]
    assert body["uses_labels"] is False and body["preview"] is None
    assert body["preview_window_start"] is None
    r = check("accuracy + 1").json()
    assert r["metrics"] == ["accuracy"] and r["uses_labels"] is True
    r = check("mean(label)").json()
    assert r["columns"] == ["label"] and r["uses_labels"] is True and r["metrics"] == []
    assert check("count() / 2").json()["uses_labels"] is False

    errors = [
        ("", "monitor_formula_empty"),
        ("1 +", "monitor_formula_syntax"),
        ("foo(1)", "monitor_formula_unknown_function"),
        ("mean(income, debt)", "monitor_formula_arguments"),
        ("quantile(income, 3)", "monitor_formula_arguments"),
        ("mean(mean(income))", "monitor_formula_nested"),
        ("[1, 2]", "monitor_formula_not_allowed"),
        ("a" * 301, "monitor_formula_too_long"),
        ("nonexistent_metric + 1", "monitor_formula_unknown_metric"),
    ]
    for formula, code in errors:
        r = check(formula)
        assert r.status_code == 422 and _code(r) == code, (formula, r.text)
    r = c.post(monitor_url(dep, "/validate-formula"), json={}, headers=world.h("admin"))
    assert r.status_code == 422 and _code(r) == "monitor_formula_empty"
    assert check("accuracy", "outsider").status_code == 403


# -------------------------------------------------------------------- alerts


def _capture(monkeypatch):
    hooks: list[tuple[str, dict]] = []
    delivered: list[dict] = []

    def fire(event, body):
        hooks.append((event, body))
        return "queued"

    def deliver(fired):
        delivered.append(fired)
        return True, None

    monkeypatch.setattr("pycaret_server.notifications._fire_webhook", fire)
    monkeypatch.setattr("pycaret_server.monitoring.delivery.deliver_fired_rule", deliver)
    monkeypatch.setattr("pycaret_server.api.monitoring._check_destination", lambda *a, **k: None)
    return hooks, delivered


def _run_monitor(dep: str, now: datetime | None = None) -> dict:
    from pycaret_server.monitor2 import engine as E

    with _session() as db:
        return E.run_monitor(db, dep, now=now)


def _traffic(world: World, n_yes: int, n_no: int, days_ago: int) -> list[dict]:
    out = predict_ok(world, SLUG, mixed_rows(n_yes, n_no))
    place_logs([out["request_id"]], days_ago)
    return out["predictions"]


def test_alert_opens_once_notifies_acknowledges_and_resolves(world: World, monkeypatch) -> None:
    hooks, delivered = _capture(monkeypatch)
    dep = make_deployment(world, SLUG)
    c, h = world.client, world.h("admin")
    channel = {"kind": "webhook", "config": {"url": "https://example.com/hook"}}
    rules = [
        rule(name="too many yes", comparator="gt", threshold=0.5, recovery_threshold=0.5,
             breach_windows=1, clear_windows=1, channels=[channel]),
        rule(name="switched off", enabled=False, breach_windows=1),
    ]  # fmt: skip
    assert put_monitor(world, dep, base_cfg(rules=rules)).status_code == 200

    yes = _traffic(world, 12, 0, 2)
    assert all(p["prediction"] == "yes" for p in yes), yes
    now = day0() - timedelta(days=1) + timedelta(hours=1)  # day -2 is closed, day -1 is open
    res = _run_monitor(dep, now)
    assert res["status"] == "ok" and res["alerts_opened"] == 1 and res["alerts_resolved"] == 0
    again = _run_monitor(dep, now)
    assert again["alerts_opened"] == 0

    alerts = c.get(monitor_url(dep, "/alerts"), headers=world.h("viewer")).json()["alerts"]
    assert len(alerts) == 1
    a = alerts[0]
    assert a["status"] == "open" and a["rule_name"] == "too many yes" and a["metric"] == "positive_rate"
    assert a["comparator"] == "gt" and a["threshold"] == 0.5 and a["last_value"] == 1.0
    assert a["occurrences"] == 1 and a["retrain"] is None and a["deployment_id"] == dep
    assert a["notifications"] == {"webhook_event": "queued", "webhook_0": "sent"}
    assert c.get(monitor_url(dep), headers=h).json()["open_alerts"] == 1

    assert len(hooks) == 1 and hooks[0][0] == "monitor.alert"
    body = hooks[0][1]
    assert body["event"] == "opened" and body["name"] == "too many yes" and body["value"] == 1.0
    assert body["deployment_id"] == dep and body["endpoint_slug"] == SLUG
    assert len(delivered) == 1 and delivered[0]["destination_kind"] == "webhook"
    assert delivered[0]["destination_config"] == {"url": "https://example.com/hook"}
    assert delivered[0]["agg_value"] == 1.0

    # Acknowledging: not for read-only roles or strangers; the alert keeps watching.
    ack = f"/api/v1/monitor-alerts/{a['id']}/acknowledge"
    assert c.post(ack, headers=world.h("wsviewer")).status_code == 403
    assert c.post(ack, headers=world.h("outsider")).status_code == 403
    assert c.post(ack).status_code == 401
    r = c.post(ack, headers=h)
    assert r.status_code == 200 and r.json()["status"] == "acknowledged" and r.json()["acknowledged_at"]
    assert c.post(ack, headers=h).json()["status"] == "acknowledged"
    missing = c.post("/api/v1/monitor-alerts/nope/acknowledge", headers=h)
    assert missing.status_code == 404 and _code(missing) == "monitor_alert_not_found"
    assert c.get(monitor_url(dep, "/alerts?status=open"), headers=h).json()["alerts"] == []
    assert len(c.get(monitor_url(dep, "/alerts?status=acknowledged"), headers=h).json()["alerts"]) == 1

    # A clean window (no "yes" at all) resolves it, even when acknowledged.
    no = _traffic(world, 0, 12, 1)
    assert all(p["prediction"] == "no" for p in no), no
    res = _run_monitor(dep)
    assert res["alerts_resolved"] == 1 and res["alerts_opened"] == 0
    resolved = c.get(monitor_url(dep, "/alerts?status=resolved"), headers=h).json()["alerts"]
    assert len(resolved) == 1 and resolved[0]["resolved_at"] and resolved[0]["id"] == a["id"]
    assert c.get(monitor_url(dep), headers=h).json()["open_alerts"] == 0
    r = c.post(ack, headers=h)
    assert r.status_code == 409 and _code(r) == "alert_is_already_resolved"
    assert len(hooks) == 1


def test_alert_retrain_without_a_schedule(world: World, monkeypatch) -> None:
    hooks, delivered = _capture(monkeypatch)
    dep = make_deployment(world, SLUG)
    rules = [rule(name="retrain me", breach_windows=1, retrain=True)]
    assert put_monitor(world, dep, base_cfg(rules=rules)).status_code == 200
    _traffic(world, 12, 0, 2)
    res = _run_monitor(dep, day0() - timedelta(days=1) + timedelta(hours=1))
    assert res["alerts_opened"] == 1
    (a,) = world.client.get(monitor_url(dep, "/alerts"), headers=world.h("admin")).json()["alerts"]
    assert a["retrain"] == {"status": "no_schedule"}
    assert delivered == [] and [e for e, _ in hooks] == ["monitor.alert"]


# ----------------------------------------------------------------- scheduler


def test_scheduler_tick(world: World, monkeypatch) -> None:
    from pycaret_server import scheduler
    from pycaret_server.db import ModelMonitor, MonitorWindow, ScheduledJob

    assert scheduler.JOB_HANDLERS["model_monitor"] is scheduler.run_model_monitor
    dep = make_deployment(world, SLUG)
    assert put_monitor(world, dep, base_cfg()).status_code == 200
    (job,) = _jobs(dep)

    scheduler.run_model_monitor(job.id)
    with _session() as db:
        j = db.get(ScheduledJob, job.id)
        assert j.last_status == "ok" and j.last_error is None and j.last_run_at is not None
        assert db.query(MonitorWindow).filter_by(deployment_id=dep).count() >= 1
        mon = db.scalar(select(ModelMonitor).where(ModelMonitor.deployment_id == dep))
        assert mon.last_status == "ok"

    def orphan(**kw) -> str:
        with _session() as db:
            j = ScheduledJob(
                workspace_id=world.ws,
                kind="model_monitor",
                target_id=kw.get("target", "no-such-deployment"),
                schedule={"interval_seconds": 3600},
                enabled=kw.get("enabled", True),
                created_by=world.ids["admin"],
            )
            db.add(j)
            db.commit()
            return j.id

    skipped = orphan()
    scheduler.run_model_monitor(skipped)
    off = orphan(enabled=False)
    scheduler.run_model_monitor(off)
    scheduler.run_model_monitor("no-such-job")  # nothing to do, no error
    with _session() as db:
        j = db.get(ScheduledJob, skipped)
        assert j.last_status == "skipped" and j.last_error == "no_monitor"
        assert db.get(ScheduledJob, off).last_status is None

    def boom(*a, **k):
        raise RuntimeError("boom")

    monkeypatch.setattr("pycaret_server.monitor2.engine.run_monitor", boom)
    scheduler.run_model_monitor(job.id)
    with _session() as db:
        j = db.get(ScheduledJob, job.id)
        assert j.last_status == "error" and "RuntimeError: boom" in (j.last_error or "")
