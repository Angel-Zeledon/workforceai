"""Pure rules of reproducibility and cost management (no server needed)."""

from __future__ import annotations

from datetime import UTC, datetime

from pycaret_server.costs.pricing import Price, cost_micro, fallback_chain, valid_target
from pycaret_server.costs.report import csv_safe
from pycaret_server.costs.usage import day_slices
from pycaret_server.repro import compare as cmp
from pycaret_server.repro import fingerprint as fp
from pycaret_server.repro import lock
from pycaret_server.repro.determinism import determinism_warnings


def test_metrics_within_tolerance():
    r = cmp.compare_metrics({"AUC": 0.9, "F1": 0.5}, {"AUC": 0.9 + 1e-9, "F1": 0.5})
    assert r["match"]
    r = cmp.compare_metrics({"AUC": 0.9}, {"AUC": 0.91})
    assert not r["match"] and r["max_rel_diff"] > 0.01
    assert not cmp.compare_metrics({"AUC": 0.9, "F1": 1}, {"AUC": 0.9})["match"]


def test_compare_trials_pairs_and_unpaired():
    a = [{"model_id": "lr", "kind": "compare", "name": "lr", "status": "succeeded", "metrics": {"x": 1.0}, "rank": 1}]
    b = a + [{"model_id": "rf", "kind": "compare", "name": "rf", "status": "succeeded", "metrics": {"x": 1.0}, "rank": 2}]
    out = cmp.compare_trials(a, b)
    assert not out["match"] and out["only_in_repeat"]
    assert cmp.compare_trials(a, a)["match"]


def test_env_diff_and_lock():
    d = cmp.diff_environments(["numpy==1.0", "a==1"], ["numpy==2.0", "b==1"])
    assert d["changed"][0]["package"] == "numpy" and d["removed"] == ["a"] and d["added"] == ["b"]
    env = {"python_version": "3.12.1", "env_hash": "h", "packages": ["numpy==1.0", "bad line", "pip==1"]}
    assert "numpy==1.0" in lock.render_requirements(env) and "pip==" not in lock.render_requirements(env)
    assert "python=3.12" in lock.render_conda(env)


def test_seeds_commit_digest():
    snap = {"setup_params": {"session_id": 42}, "plan_params": {"random_state": 1}}
    assert fp.extract_seeds(snap) == {"setup_params.session_id": 42, "plan_params.random_state": 1}
    assert fp.valid_commit("ABCDEF1") == "abcdef1" and fp.valid_commit("xyz") is None
    assert fp._scrub_remote("https://u:tok@host/x.git") == "https://host/x.git"
    assert fp.hash_json({"a": 1, "b": 2}) == fp.hash_json({"b": 2, "a": 1})


def test_determinism_warnings():
    codes = {w["code"] for w in determinism_warnings({"model_id": "xgboost", "setup_params": {"use_gpu": True}}, seeds={})}
    assert {"no_seed", "gpu_boosting"} <= codes
    ok = determinism_warnings({"model_id": "lr"}, seeds={"s": 1}, image_digest="sha256:" + "a" * 64)
    assert ok == []


def test_pricing_and_slices():
    assert valid_target("agent:abcdefgh") and not valid_target("x")
    assert fallback_chain("agent:abcdefgh") == ["agent:abcdefgh", "agent", "default"]
    p = Price(target="server", cpu_hour_micro=1_000_000, gpu_hour_micro=2_000_000, mem_gb_hour_micro=500_000)
    assert cost_micro(p, cpu_hours=2, gpu_hours=1, mem_gb_hours=4) == 6_000_000
    s = day_slices(datetime(2026, 12, 1, 23, tzinfo=UTC), datetime(2026, 12, 3, 1, tzinfo=UTC))
    assert [x[0] for x in s] == ["2026-12-01", "2026-12-02", "2026-12-03"]
    assert csv_safe("=1+1").startswith("'") and csv_safe("ok") == "ok"


def test_dataset_version_resolver_seam(monkeypatch):
    """A registered resolver wins; a failing one is skipped; no answer falls back to ``{}``."""
    from pycaret_server.repro import service

    monkeypatch.setattr(service, "_RESOLVERS", [])
    assert service.resolve_dataset_version(None, None, "a" * 64) == {}
    service.register_dataset_version_resolver(lambda db, ds, h: 1 / 0)
    service.register_dataset_version_resolver(
        lambda db, ds, h: {"dataset_id": "dv1", "data_version": 4, "extra": "dropped"}
    )
    assert service.resolve_dataset_version(None, "ds", "a" * 64) == {"dataset_id": "dv1", "data_version": 4}
