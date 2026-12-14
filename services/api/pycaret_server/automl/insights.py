"""Leaderboard insights: holdout next to CV, speed, size, the efficient frontier and
which model to pick, with the reason.

Everything is read from stored trial rows (metrics, ``explain``, duration, size);
nothing is retrained. Recommendation rules (own design):

- ``most_accurate``: the best score on the chosen metric (full-data models
  first when the run had a screening stage).
- ``fast_accurate``: among models on the accuracy-vs-latency frontier whose
  score is within ``FAST_TOLERANCE`` of the best, the fastest to predict.
- ``deployment``: among full-data models within ``DEPLOY_TOLERANCE`` of the
  best, without an overfitting flag or metric warnings, the fastest; then the
  smallest. Falls back to the most accurate model when none qualifies.
"""

from __future__ import annotations

from typing import Any

from pycaret_server.automl.search import block_of, stage_of
from pycaret_server.runs.ranking import (
    choose_metric,
    configured_metric,
    finite,
    metric_direction,
    rank_order,
)

FAST_TOLERANCE = 0.01
DEPLOY_TOLERANCE = 0.02
MAX_COMPARE = 6


def _relative_gap(score: float, best: float, hib: bool) -> float:
    """How much worse ``score`` is than ``best``, as a share of ``best``."""
    denom = abs(best) if abs(best) > 1e-12 else 1.0
    return (best - score) / denom if hib else (score - best) / denom


def pareto(points: list[tuple[str, float, float]], hib: bool) -> set[str]:
    """Ids on the frontier of (score, cost): no other point is at least as good on
    both and strictly better on one. Lower cost is better."""
    out: set[str] = set()
    for pid, s, c in points:
        dominated = False
        for qid, s2, c2 in points:
            if qid == pid:
                continue
            better_or_equal = (s2 >= s if hib else s2 <= s) and c2 <= c
            strictly = (s2 > s if hib else s2 < s) or c2 < c
            if better_or_equal and strictly:
                dominated = True
                break
        if not dominated:
            out.add(pid)
    return out


def _holdout(trial: Any, metric: str | None) -> float | None:
    over = (trial.explain or {}).get("overfit") if isinstance(trial.explain, dict) else None
    if not isinstance(over, dict) or metric is None:
        return None
    name = str(over.get("metric") or "")
    if name.lower().rstrip(".") != metric.lower().rstrip("."):
        return None
    return finite(over.get("holdout"))


def _latency(trial: Any) -> dict[str, Any] | None:
    lat = (trial.explain or {}).get("latency") if isinstance(trial.explain, dict) else None
    return lat if isinstance(lat, dict) else None


def _warnings(trial: Any) -> bool:
    notes = (trial.params or {}).get("_notes") if isinstance(trial.params, dict) else None
    return bool(notes)


def _overfit(trial: Any) -> bool:
    over = (trial.explain or {}).get("overfit") if isinstance(trial.explain, dict) else None
    return bool(isinstance(over, dict) and over.get("flagged"))


def metrics_of(trials: list[Any]) -> list[str]:
    """Every numeric metric the succeeded trials report, first-seen order."""
    seen: dict[str, None] = {}
    for t in trials:
        for k, v in (t.metrics or {}).items():
            if finite(v) is not None and not str(k).startswith("_"):
                seen.setdefault(str(k), None)
    return list(seen)


def build(run: Any, trials: list[Any], metric: str | None = None) -> dict[str, Any]:
    """The insights payload of ``GET /runs/{id}/automl/insights``."""
    block = block_of(run)
    snap = run.snapshot or {}
    task = (block or {}).get("task") or snap.get("task")
    done = [t for t in trials if t.status == "succeeded" and t.metrics]
    candidates = [t for t in done if not t.is_baseline]
    rows_metrics = [dict(t.metrics or {}) for t in candidates]
    chosen = choose_metric(task, metric or configured_metric(snap.get("plan_params")), rows_metrics)
    hib = metric_direction(chosen, task) if chosen else True
    order = rank_order(rows_metrics, chosen, hib)
    staged = bool(block and block.get("stages") == 2) and any(
        stage_of(t, block) == 2 for t in candidates
    )
    if staged:
        order = [i for i in order if stage_of(candidates[i], block) == 2] + [
            i for i in order if stage_of(candidates[i], block) != 2
        ]

    rows: list[dict[str, Any]] = []
    for pos, i in enumerate(order, start=1):
        t = candidates[i]
        lat = _latency(t)
        own = (t.params or {}).get("_automl") if isinstance(t.params, dict) else None
        own = own if isinstance(own, dict) else {}
        rows.append(
            {
                "trial_id": t.id,
                "name": t.name or t.model_id,
                "model_id": t.model_id,
                "kind": t.kind,
                "position": pos,
                "stage": stage_of(t, block),
                "sample": own.get("sample"),
                "full_data": stage_of(t, block) == 2 or not own.get("sample"),
                "cv": finite((t.metrics or {}).get(chosen)) if chosen else None,
                "holdout": _holdout(t, chosen),
                "train_ms": t.duration_ms,
                "latency_ms_1k": finite((lat or {}).get("ms_per_1k_rows")),
                "latency_ms_row": finite((lat or {}).get("ms_single_row")),
                "size_bytes": t.size_bytes,
                "overfit": _overfit(t),
                "warnings": _warnings(t),
                "promoted": bool(t.fitted_pipeline_id),
                "imbalance": (t.params or {}).get("_imbalance") if isinstance(t.params, dict) else None,
                "metrics": {k: finite(v) for k, v in (t.metrics or {}).items() if finite(v) is not None},
            }
        )

    def frontier(cost_key: str) -> set[str]:
        pts = [
            (r["trial_id"], r["cv"], r[cost_key])
            for r in rows
            if r["cv"] is not None and r[cost_key] is not None
        ]
        return pareto(pts, hib)

    speed_front = frontier("latency_ms_1k")
    train_front = frontier("train_ms")
    for r in rows:
        r["frontier_latency"] = r["trial_id"] in speed_front
        r["frontier_train"] = r["trial_id"] in train_front

    recs = recommend(rows, hib)
    baseline = next((t for t in done if t.is_baseline), None)
    return {
        "run_id": run.id,
        "task": task,
        "metric": chosen,
        "higher_is_better": hib,
        "metrics": metrics_of(done),
        "rows": rows,
        "baseline": (
            {"trial_id": baseline.id, "cv": finite((baseline.metrics or {}).get(chosen))}
            if baseline is not None and chosen
            else None
        ),
        "recommendations": recs,
        "mode": (block or {}).get("mode"),
        "tolerances": {"fast": FAST_TOLERANCE, "deployment": DEPLOY_TOLERANCE},
    }


def recommend(rows: list[dict[str, Any]], hib: bool) -> list[dict[str, Any]]:
    """Up to three picks with a reason code and the numbers behind it."""
    scored = [r for r in rows if r["cv"] is not None]
    if not scored:
        return []
    best = scored[0]
    out: list[dict[str, Any]] = [
        {
            "kind": "most_accurate",
            "trial_id": best["trial_id"],
            "reason": "best_score",
            "params": {"score": best["cv"]},
        }
    ]
    fast_pool = [
        r
        for r in scored
        if r["frontier_latency"]
        and r["latency_ms_1k"] is not None
        and _relative_gap(r["cv"], best["cv"], hib) <= FAST_TOLERANCE
    ]
    if fast_pool:
        fast = min(fast_pool, key=lambda r: (r["latency_ms_1k"], r["position"]))
        out.append(
            {
                "kind": "fast_accurate",
                "trial_id": fast["trial_id"],
                "reason": "same_accuracy_faster" if fast is not best else "best_and_fastest",
                "params": {
                    "score": fast["cv"],
                    "gap_pct": round(_relative_gap(fast["cv"], best["cv"], hib) * 100, 2),
                    "speedup": (
                        round(best["latency_ms_1k"] / fast["latency_ms_1k"], 1)
                        if best["latency_ms_1k"] and fast["latency_ms_1k"]
                        else None
                    ),
                },
            }
        )
    deploy_pool = [
        r
        for r in scored
        if r["full_data"]
        and not r["overfit"]
        and not r["warnings"]
        and _relative_gap(r["cv"], best["cv"], hib) <= DEPLOY_TOLERANCE
    ]
    if deploy_pool:
        pick = min(
            deploy_pool,
            key=lambda r: (
                r["latency_ms_1k"] if r["latency_ms_1k"] is not None else float("inf"),
                r["size_bytes"] if r["size_bytes"] is not None else float("inf"),
                r["position"],
            ),
        )
        reason = "stable_fast_close_to_best"
    else:
        pick, reason = best, "no_clean_candidate"
    out.append(
        {
            "kind": "deployment",
            "trial_id": pick["trial_id"],
            "reason": reason,
            "params": {
                "score": pick["cv"],
                "gap_pct": round(_relative_gap(pick["cv"], best["cv"], hib) * 100, 2),
                "holdout": pick["holdout"],
            },
        }
    )
    return out


def compare(trials: list[Any], task: str | None) -> dict[str, Any]:
    """Side-by-side metrics of 2-6 trials, with the difference to the first."""
    metrics = metrics_of(trials)
    first = trials[0]
    rows = []
    for t in trials:
        lat = _latency(t)
        vals = {m: finite((t.metrics or {}).get(m)) for m in metrics}
        diffs = {}
        for m in metrics:
            a, b = vals[m], finite((first.metrics or {}).get(m))
            diffs[m] = None if a is None or b is None else round(a - b, 6)
        rows.append(
            {
                "trial_id": t.id,
                "name": t.name or t.model_id,
                "model_id": t.model_id,
                "status": t.status,
                "metrics": vals,
                "diff_to_first": diffs,
                "train_ms": t.duration_ms,
                "latency_ms_1k": finite((lat or {}).get("ms_per_1k_rows")),
                "size_bytes": t.size_bytes,
                "overfit": _overfit(t),
            }
        )
    return {
        "metrics": metrics,
        "higher_is_better": {m: metric_direction(m, task) for m in metrics},
        "trials": rows,
    }
