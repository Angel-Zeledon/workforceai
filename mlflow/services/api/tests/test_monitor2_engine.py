"""Monitoring v2 without HTTP: profiles and distances, formulas, settings validation, metrics,
windows from prediction logs (drift, data quality, delayed labels, segments, custom metrics),
alert hysteresis and the retrain hook."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker

from pycaret_server.errors import ApiError
from pycaret_server.monitor2 import alerts as A
from pycaret_server.monitor2 import config as C
from pycaret_server.monitor2 import engine as E
from pycaret_server.monitor2 import formula as F
from pycaret_server.monitor2 import metrics as M
from pycaret_server.monitor2 import stats as S

# ───────────────────────────────────────────────────────────── stats


def test_numeric_profile_and_psi_against_itself_and_a_shift() -> None:
    ref = [float(i % 100) for i in range(1000)]
    prof = S.numeric_profile(ref)
    assert prof["kind"] == "number" and len(prof["edges"]) >= 3
    assert sum(prof["shares"]) == pytest.approx(1.0)
    psi_same, js_same = S.drift(prof, ref)
    assert psi_same < 0.01 and js_same < 0.05
    psi_shift, js_shift = S.drift(prof, [v + 60 for v in ref])
    assert psi_shift > 0.5 and js_shift > js_same


def test_low_cardinality_numbers_and_categories_use_levels() -> None:
    prof = S.column_profile([0, 1, 1, 0, 1] * 40)
    assert prof["kind"] == "number" and prof["levels"] == {"0": 0.4, "1": 0.6}
    cat = S.column_profile(["a", "b", "b", None] * 50)
    assert cat["kind"] == "choice" and cat["missing_rate"] == 0.25 and cat["complete"]
    psi, _ = S.drift(cat, ["b"] * 100)
    assert psi > 0.2
    assert S.drift(cat, [None, None]) == (None, None)


def test_js_distance_bounds() -> None:
    assert S.js_distance([1, 0], [1, 0]) == 0.0
    assert S.js_distance([1, 0], [0, 1]) == pytest.approx(1.0)


def test_quality_rates() -> None:
    num = S.numeric_profile([float(i) for i in range(100)])
    q = S.quality(num, [5.0, 500.0, None, "x"], 4)
    assert q["missing_rate"] == 0.25 and q["out_of_range_rate"] == 0.25
    assert q["type_violation_rate"] == 0.25
    cat = S.choice_profile(["a", "b"] * 10)
    q2 = S.quality(cat, ["a", "zzz", "zzz", "b"], 4)
    assert q2["new_category_rate"] == 0.5 and q2["new_levels"] == ["zzz"]


def test_ndcg() -> None:
    ref = {"a": 0.6, "b": 0.3, "c": 0.1}
    assert S.ndcg(ref, {"a": 0.5, "b": 0.4, "c": 0.1}) == pytest.approx(1.0)
    assert S.ndcg(ref, {"a": 0.1, "b": 0.3, "c": 0.6}) < 0.9
    assert S.ndcg({"a": 1.0}, {"a": 1.0}) is None


# ───────────────────────────────────────────────────────────── formulas


def _ev(src: str, metrics: dict | None = None, rows: list | None = None):
    return F.evaluate(F.parse(src), metrics or {}, [F.row_env(r) for r in (rows or [])])


def test_formula_aggregates_and_window_metrics() -> None:
    rows = [
        {"income": 10, "prediction": "yes", "score": 0.9, "label": "yes"},
        {"income": 30, "prediction": "no", "score": 0.2, "label": None},
        {"income": None, "prediction": "yes", "score": 0.7, "label": "no"},
    ]
    assert _ev("count()", rows=rows) == 3
    assert _ev("mean(income)", rows=rows) == 20
    assert _ev('rate(prediction == "yes")', rows=rows) == pytest.approx(2 / 3, abs=1e-6)
    assert _ev("missing(income)", rows=rows) == pytest.approx(1 / 3, abs=1e-6)
    assert _ev("rate(prediction == label)", rows=rows) == 0.5  # unlabelled row skipped
    assert _ev("quantile(score, 0.5)", rows=rows) == 0.7
    assert _ev("max(score) - min(score)", rows=rows) == pytest.approx(0.7)
    assert _ev("accuracy - 0.9", {"accuracy": 0.95}) == pytest.approx(0.05)
    assert _ev("accuracy > 0.9 and predictions >= 10", {"accuracy": 0.95, "predictions": 12}) == 1.0
    assert _ev("accuracy / 0", {"accuracy": 0.95}) is None
    assert _ev("accuracy", {}) is None
    assert _ev("mean(income)", rows=[]) is None


@pytest.mark.parametrize(
    ("src", "code"),
    [
        ("", "monitor_formula_empty"),
        ("x" * 301, "monitor_formula_too_long"),
        ("mean(", "monitor_formula_syntax"),
        ("__import__('os')", "monitor_formula_unknown_function"),
        ("income.real", "monitor_formula_not_allowed"),
        ("[1, 2]", "monitor_formula_not_allowed"),
        ("lambda: 1", "monitor_formula_not_allowed"),
        ("mean(mean(x))", "monitor_formula_nested"),
        ("quantile(x, 2)", "monitor_formula_arguments"),
        ("count(x)", "monitor_formula_arguments"),
        ("missing(1)", "monitor_formula_arguments"),
        ("mean(x, y=1)", "monitor_formula_unknown_function"),
        ("1 ** 2", "monitor_formula_not_allowed"),
    ],
)
def test_formula_refusals(src: str, code: str) -> None:
    with pytest.raises(F.FormulaError) as e:
        F.parse(src)
    assert e.value.code == code


def test_formula_names_and_label_use() -> None:
    tree = F.parse("accuracy - rate(prediction == label) + mean(income)")
    metrics, columns = F.names(tree)
    assert metrics == {"accuracy"} and columns == {"prediction", "label", "income"}
    assert F.uses_labels(tree, C.PERF_METRICS)
    assert not F.uses_labels(F.parse("mean(income)"), C.PERF_METRICS)


# ───────────────────────────────────────────────────────────── settings


def _rule(**kw) -> dict:
    base = {"name": "r", "metric": "prediction_psi", "comparator": "gt", "threshold": 0.2}
    return {**base, **kw}


def test_config_defaults_and_bounds() -> None:
    cfg = C.validate({}, features=None, task=None)
    assert cfg == C.defaults("day")
    cfg = C.validate(
        {
            "enabled": True,
            "granularity": "hour",
            "segments": ["region"],
            "custom_metrics": [{"name": "yes_rate", "formula": 'rate(prediction == "yes")'}],
            "rules": [_rule(recovery_threshold=0.1), _rule(name="c", metric="custom:yes_rate")],
            "baseline": {"kind": "reference_window", "start": "2026-01-01T00:00:00Z", "end": "2026-01-08"},
        },
        features=["region", "income"],
        task="classification",
    )
    assert cfg["lookback_windows"] == 48 and cfg["rules"][0]["breach_windows"] == 2
    assert cfg["rules"][0]["id"] != cfg["rules"][1]["id"]
    assert cfg["baseline"]["kind"] == "reference_window"


@pytest.mark.parametrize(
    ("body", "code"),
    [
        ({"nope": 1}, "monitor_config_unknown_key"),
        ({"granularity": "month"}, "monitor_config_out_of_range"),
        ({"lookback_windows": 0}, "monitor_config_out_of_range"),
        ({"explain_sample_rate": 0.5}, "monitor_config_out_of_range"),
        ({"segments": ["a", "b", "c", "d"]}, "monitor_too_many_segments"),
        ({"segments": ["ghost"]}, "monitor_unknown_column"),
        ({"custom_metrics": [{"name": "1bad", "formula": "count()"}]}, "monitor_custom_metric_name"),
        ({"custom_metrics": [{"name": "accuracy", "formula": "count()"}]}, "monitor_custom_metric_name"),
        ({"custom_metrics": [{"name": "ok", "formula": "mean("}]}, "monitor_formula_syntax"),
        ({"rules": [_rule(metric="nope")]}, "monitor_rule_unknown_metric"),
        ({"rules": [_rule(metric="mae")]}, "monitor_rule_metric_wrong_task"),
        ({"rules": [_rule(recovery_threshold=0.3)]}, "monitor_rule_recovery_side"),
        ({"rules": [_rule(comparator="eq")]}, "monitor_rule_invalid"),
        ({"rules": [_rule(channels=[{"kind": "sms"}])]}, "monitor_rule_invalid"),
        ({"rules": [_rule()] * 21}, "monitor_too_many_rules"),
        ({"baseline": {"kind": "reference_window", "start": "2026-02-01", "end": "2026-01-01"}}, "monitor_baseline_invalid"),
    ],
)
def test_config_refusals(body: dict, code: str) -> None:
    with pytest.raises(ApiError) as e:
        C.validate(body, features=["region", "income"], task="classification")
    assert e.value.code == code


def test_merged_keeps_stored_values_and_adds_new_keys() -> None:
    out = C.merged({"granularity": "week", "min_rows": 50, "old_key": 1})
    assert out["granularity"] == "week" and out["min_rows"] == 50 and "old_key" not in out
    assert out["lookback_windows"] == C.DEFAULT_LOOKBACK["week"]


# ───────────────────────────────────────────────────────────── metrics


def test_classification_and_regression_metrics() -> None:
    m = M.classification(["1", 0, 1.0, 0], [1, 1, 1, 0], positive="1", scores=[0.9, 0.6, 0.8, 0.1])
    assert m["accuracy"] == 0.75 and m["precision"] == pytest.approx(2 / 3, abs=1e-6)
    assert m["recall"] == 1.0 and m["auc"] == 1.0 and m["log_loss"] > 0
    multi = M.classification(["a", "b", "c"], ["a", "b", "b"], positive=None, multiclass=True)
    assert multi["accuracy"] == pytest.approx(2 / 3, abs=1e-6) and multi["auc"] is None
    r = M.regression([1, 2, 3, "x"], [1, 2, 5, 1])
    assert r["mae"] == pytest.approx(2 / 3, abs=1e-6) and r["bias"] == pytest.approx(2 / 3, abs=1e-6)
    assert M.regression([], [])["mae"] is None
    assert M.auc([0.1, 0.2], [True, True]) is None
    assert M.auc([0.5, 0.5], [True, False]) == 0.5


def test_window_start() -> None:
    t = datetime(2026, 12, 9, 15, 42, tzinfo=UTC)  # a Wednesday
    assert E.window_start(t, "hour") == datetime(2026, 12, 9, 15, tzinfo=UTC)
    assert E.window_start(t, "day") == datetime(2026, 12, 9, tzinfo=UTC)
    assert E.window_start(t, "week") == datetime(2026, 12, 7, tzinfo=UTC)


# ───────────────────────────────────────────────────────────── windows from logs


@pytest.fixture
def db() -> Session:
    from pycaret_server.db import Base

    eng = create_engine("sqlite://", future=True)
    Base.metadata.create_all(eng)
    with sessionmaker(bind=eng, expire_on_commit=False)() as s:
        yield s


@pytest.fixture
def quiet(monkeypatch) -> list:
    """No webhook threads or HTTP: capture what would be sent."""
    sent: list = []
    import pycaret_server.monitoring.delivery as delivery
    import pycaret_server.notifications as notifications

    monkeypatch.setattr(notifications, "_fire_webhook", lambda ev, body: sent.append((ev, body)) or "queued")
    monkeypatch.setattr(delivery, "deliver_fired_rule", lambda fired: (sent.append(("channel", fired)), (True, None))[1])
    return sent


T0 = datetime(2026, 11, 2, tzinfo=UTC)  # a Monday


def _deployment(db: Session):
    from pycaret_server.db import Deployment

    d = Deployment(
        workspace_id="ws",
        pipeline_id=None,
        endpoint_slug=f"dep-{uuid.uuid4().hex[:6]}",
        status="active",
        auth_mode="workspace",
        created_by="u",
        created_at=T0,
    )
    db.add(d)
    db.commit()
    return d


def _log(db: Session, d, when: datetime, rows: list[dict], preds: list, *, ids=None, status="ok"):
    from pycaret_server.db import PredictionLog

    rid = str(uuid.uuid4())
    db.add(
        PredictionLog(
            deployment_id=d.id,
            workspace_id=d.workspace_id,
            request_id=rid,
            n_rows=len(rows),
            latency_ms=1.0,
            status=status,
            request_sample=rows,
            response_sample=[
                {"index": i, "prediction": p, "probabilities": {"yes": pr, "no": 1 - pr}}
                for i, (p, pr) in enumerate(preds)
            ]
            if status == "ok"
            else None,
            meta={"ids": ids} if ids else None,
            created_at=when,
        )
    )
    db.commit()
    return rid


def _traffic(db: Session, d, day: datetime, n: int, *, shifted: bool = False, prefix: str = "p"):
    """``n`` single-row calls on ``day``; reference days are balanced, shifted days mostly "yes"."""
    for i in range(n):
        yes = (i % 10) < (9 if shifted else 5)
        region = ("west" if i % 4 == 0 else "north") if shifted else ("north" if i % 2 else "south")
        row = {"income": 1000.0 + i if shifted and i % 5 == 0 else 40.0 + (i % 20), "region": region}
        if shifted and i % 10 == 0:
            row.pop("income")
        _log(
            db,
            d,
            day + timedelta(minutes=i),
            [row],
            [("yes" if yes else "no", 0.8 if yes else 0.2)],
            ids=[f"{prefix}{i}"],
        )


def _monitor(db: Session, d, **cfg):
    from pycaret_server.db import ModelMonitor

    body = {
        "enabled": True,
        "granularity": "day",
        "lookback_windows": 30,
        "min_rows": 20,
        "min_labelled": 10,
        "baseline": {"kind": "reference_window", "start": T0.isoformat(), "end": (T0 + timedelta(days=1)).isoformat()},
        **cfg,
    }
    mon = ModelMonitor(workspace_id=d.workspace_id, deployment_id=d.id, config=C.validate(body, features=None, task=None))
    db.add(mon)
    db.commit()
    return mon


def _truth(db: Session, d, items: dict[str, str]) -> None:
    from pycaret_server.db import MonitorGroundTruth

    for pid, v in items.items():
        db.add(MonitorGroundTruth(workspace_id=d.workspace_id, deployment_id=d.id, prediction_id=pid, value=v, observed_at=T0))
    db.commit()


def _windows(db: Session, d) -> dict:
    from pycaret_server.db import MonitorWindow

    rows = db.scalars(select(MonitorWindow).where(MonitorWindow.deployment_id == d.id)).all()
    return {E._aware(w.window_start): w for w in rows}  # noqa: SLF001


def test_windows_drift_quality_performance_and_metric_points(db, quiet) -> None:
    from pycaret_server.db import MetricPoint

    d = _deployment(db)
    _traffic(db, d, T0, 60, prefix="ref")
    _traffic(db, d, T0 + timedelta(days=1), 60, prefix="same")
    _traffic(db, d, T0 + timedelta(days=2), 60, shifted=True, prefix="new")
    _log(db, d, T0 + timedelta(days=2, hours=5), [{"income": 1}], [], status="error")
    # Real answers: the model is right on "same", wrong on half of "new".
    _truth(db, d, {f"same{i}": ("yes" if (i % 10) < 5 else "no") for i in range(60)})
    _truth(db, d, {f"new{i}": ("no" if i % 2 else ("yes" if (i % 10) < 9 else "no")) for i in range(60)})
    _monitor(db, d, segments=["region"], custom_metrics=[{"name": "yes_share", "formula": 'rate(prediction == "yes")'}])

    now = T0 + timedelta(days=3, hours=1)
    out = E.run_monitor(db, d.id, now=now)
    assert out["status"] == "ok" and out["computed"] >= 4
    w = _windows(db, d)
    same, new, today = w[T0 + timedelta(days=1)], w[T0 + timedelta(days=2)], w[T0 + timedelta(days=3)]
    assert same.status == "closed" and today.status == "open"
    ms, mn = same.metrics, new.metrics
    assert ms["predictions"] == 60 and ms["positive_rate"] == 0.5
    assert ms["prediction_psi"] < 0.05 < mn["prediction_psi"] and mn["prediction_js"] > ms["prediction_js"]
    assert mn["positive_rate"] == 0.9
    assert ms["dq_new_category_rate"] == 0 < mn["dq_new_category_rate"]
    assert mn["dq_out_of_range_rate"] > 0 and mn["dq_schema_violation_rate"] > 0
    assert mn["feature_psi_max"] > ms["feature_psi_max"]
    assert new.details["schema"]["missing_columns"] == {"income": 6}
    assert mn["error_rate"] == pytest.approx(1 / 61, abs=1e-6)
    # Performance from the joined answers (label delay 0: final).
    assert same.perf_status == "final" and ms["accuracy"] == 1.0 and ms["label_coverage"] == 1.0
    assert mn["accuracy"] < 1.0 and new.n_labelled == 60
    assert ms["custom:yes_share"] == 0.5
    seg = {s["level"]: s for s in same.details["segments"]["region"]}
    assert set(seg) == {"north", "south"} and seg["north"]["n"] == 30
    # Closed windows are mirrored as MetricPoint rows for the existing charts and rules.
    names = {
        m.metric
        for m in db.scalars(select(MetricPoint).where(MetricPoint.deployment_id == d.id)).all()
    }
    assert {"m2:accuracy", "m2:prediction_psi", "m2:custom:yes_share"} <= names
    assert db.scalar(select(MetricPoint).where(MetricPoint.metric == "m2:accuracy", MetricPoint.ts_bucket == T0 + timedelta(days=3))) is None

    # A second run recomputes only what may change (the open window), idempotently.
    again = E.run_monitor(db, d.id, now=now)
    assert again["computed"] == 1 and len(_windows(db, d)) == len(w)


def test_label_delay_keeps_windows_provisional(db, quiet) -> None:
    d = _deployment(db)
    _traffic(db, d, T0, 40, prefix="ref")
    _traffic(db, d, T0 + timedelta(days=1), 40, prefix="a")
    _monitor(db, d, label_delay_hours=72)
    now = T0 + timedelta(days=2, hours=1)
    E.run_monitor(db, d.id, now=now)
    w = _windows(db, d)[T0 + timedelta(days=1)]
    assert w.status == "closed" and w.perf_status == "provisional" and "accuracy" not in w.metrics
    _truth(db, d, {f"a{i}": "yes" for i in range(40)})
    E.run_monitor(db, d.id, now=now + timedelta(days=3))
    w = _windows(db, d)[T0 + timedelta(days=1)]
    assert w.perf_status == "final" and w.metrics["accuracy"] == 0.5


def test_join_by_request_id_and_row_index(db, quiet) -> None:
    d = _deployment(db)
    rid = _log(db, d, T0 + timedelta(hours=1), [{"x": 1}, {"x": 2}], [("yes", 0.9), ("no", 0.1)])
    from pycaret_server.db import PredictionLog

    logs = db.scalars(select(PredictionLog).where(PredictionLog.request_id == rid)).all()
    rows = E.log_rows(list(logs), "yes")
    assert [r["_pid"] for r in rows] == [f"{rid}:0", f"{rid}:1"] and rows[0]["score"] == 0.9
    _truth(db, d, {f"{rid}:1": "yes"})
    assert E._attach_labels(db, d.id, rows) == 1 and rows[1]["label"] == "yes"  # noqa: SLF001


def _alert_world(db: Session, values: list[float | None], **rule):
    from pycaret_server.db import ModelMonitor, MonitorWindow

    d = _deployment(db)
    cfg = C.validate(
        {
            "enabled": True,
            "rules": [
                {
                    "id": "r1",
                    "name": "Too many yes",
                    "metric": "positive_rate",
                    "comparator": "gt",
                    "threshold": 0.7,
                    "recovery_threshold": 0.6,
                    "breach_windows": 2,
                    "clear_windows": 2,
                    **rule,
                }
            ],
        },
        features=None,
        task=None,
    )
    mon = ModelMonitor(workspace_id="ws", deployment_id=d.id, config=cfg)
    db.add(mon)
    for i, v in enumerate(values):
        db.add(
            MonitorWindow(
                workspace_id="ws",
                deployment_id=d.id,
                granularity="day",
                window_start=T0 + timedelta(days=i),
                window_end=T0 + timedelta(days=i + 1),
                status="closed",
                perf_status="none",
                n_logs=1,
                n_rows=1,
                n_labelled=0,
                metrics={"positive_rate": v},
                details={},
            )
        )
    db.commit()
    return d, mon, cfg


def _alerts(db: Session, d):
    from pycaret_server.db import MonitorAlert

    return db.scalars(select(MonitorAlert).where(MonitorAlert.deployment_id == d.id)).all()


def test_alert_hysteresis_opens_after_breach_windows_and_resolves_after_clean_ones(db, quiet) -> None:
    # 0.8 once (not enough), a gap, 0.8 twice -> open; 0.65 is between (no change); 0.5 twice -> resolved.
    d, mon, cfg = _alert_world(db, [0.8, 0.5, 0.8, 0.9, 0.65, 0.95, 0.5, 0.5])
    res = A.evaluate(db, mon, d, cfg, now=T0 + timedelta(days=9))
    alerts = _alerts(db, d)
    assert res == {"opened": 1, "resolved": 1} and len(alerts) == 1
    a = alerts[0]
    assert a.status == "resolved" and a.occurrences == 2 and a.last_value == 0.5
    assert E._aware(a.first_window_start) == T0 + timedelta(days=3)  # noqa: SLF001
    events = [e for e in quiet if e[0] == "monitor.alert"]
    assert len(events) == 1 and events[0][1]["metric"] == "positive_rate"
    assert mon.state["rules"]["r1"]["last"] == (T0 + timedelta(days=7)).isoformat()
    # Nothing new: a second evaluation changes nothing.
    assert A.evaluate(db, mon, d, cfg, now=T0 + timedelta(days=9)) == {"opened": 0, "resolved": 0}


def test_missing_values_do_not_move_the_streaks(db, quiet) -> None:
    d, mon, cfg = _alert_world(db, [0.8, None, 0.8], breach_windows=2)
    A.evaluate(db, mon, d, cfg, now=T0 + timedelta(days=5))
    assert len(_alerts(db, d)) == 1


def test_channels_and_retrain_hook(db, quiet) -> None:
    d, mon, cfg = _alert_world(
        db,
        [0.9],
        breach_windows=1,
        retrain=True,
        channels=[{"kind": "slack", "config": {"webhook_url": "https://hooks.example.com/x"}}],
    )
    A.evaluate(db, mon, d, cfg, now=T0 + timedelta(days=2))
    a = _alerts(db, d)[0]
    assert a.notifications["slack_0"] == "sent" and a.notifications["webhook_event"] == "queued"
    channel = [e for e in quiet if e[0] == "channel"][0][1]
    assert channel["destination_kind"] == "slack" and channel["agg_value"] == 0.9
    assert a.retrain == {"status": "no_schedule"}


def test_retrain_hook_starts_the_deployment_retrain(db, quiet, monkeypatch) -> None:
    from types import SimpleNamespace

    from pycaret_server.db import ScheduledJob

    d, mon, cfg = _alert_world(db, [0.9], breach_windows=1, retrain=True)
    db.add(ScheduledJob(workspace_id="ws", kind="deployment_retrain", target_id=d.id, schedule={"interval_seconds": 86400}, created_by="u"))
    db.commit()
    import pycaret_server.retraining as retraining

    calls = []
    monkeypatch.setattr(
        retraining, "start_retrain", lambda s, sched: calls.append(sched.id) or SimpleNamespace(status="pending", id="dec1")
    )
    A.evaluate(db, mon, d, cfg, now=T0 + timedelta(days=2))
    a = _alerts(db, d)[0]
    assert len(calls) == 1 and a.retrain["status"] == "pending" and a.retrain["decision_id"] == "dec1"


def test_performance_rules_wait_for_final_windows(db, quiet) -> None:
    from pycaret_server.db import MonitorWindow

    d, mon, cfg = _alert_world(db, [], metric="accuracy", comparator="lt", threshold=0.8, recovery_threshold=0.85, breach_windows=1)
    for i, (acc, st) in enumerate([(0.5, "provisional"), (0.5, "final")]):
        db.add(
            MonitorWindow(
                workspace_id="ws", deployment_id=d.id, granularity="day",
                window_start=T0 + timedelta(days=i), window_end=T0 + timedelta(days=i + 1),
                status="closed", perf_status=st, n_logs=1, n_rows=1, n_labelled=1,
                metrics={"accuracy": acc}, details={},
            )
        )  # fmt: skip
    db.commit()
    A.evaluate(db, mon, d, cfg, now=T0 + timedelta(days=3))
    # The first window may still get answers: the walk stops there.
    assert _alerts(db, d) == [] and mon.state["rules"]["r1"]["last"] is None
    first = db.scalar(
        select(MonitorWindow).where(
            MonitorWindow.deployment_id == d.id, MonitorWindow.perf_status == "provisional"
        )
    )
    first.perf_status = "final"
    db.commit()
    A.evaluate(db, mon, d, cfg, now=T0 + timedelta(days=3))
    alerts = _alerts(db, d)
    assert len(alerts) == 1 and E._aware(alerts[0].first_window_start) == T0  # noqa: SLF001


def test_trips() -> None:
    assert A.trips(1, "gt", 0.5) and not A.trips(0.5, "gt", 0.5) and A.trips(0.5, "gte", 0.5)
    assert A.trips(0.1, "lt", 0.5) and A.trips(0.5, "lte", 0.5) and not A.trips(0.6, "lte", 0.5)


def test_run_monitor_without_monitor_is_skipped(db) -> None:
    d = _deployment(db)
    assert E.run_monitor(db, d.id)["status"] == "skipped"
