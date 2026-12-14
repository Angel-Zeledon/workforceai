"""Smart diff between two runs (pure, no I/O).

``diff_runs`` takes two plain run summaries (``RunView``: the dispatch snapshot
plus the best metrics) and returns what changed: config / hyperparameter keys,
feature columns, dataset size and distribution, the seed, and the delta on the
target metric. ``impact`` lists the changed areas ordered by *plausible* effect
on the metric. The order is a heuristic (dataset > features > hyperparameters >
seed), not a causal attribution.
"""

from __future__ import annotations

import json
import math
from typing import Any

MAX_ITEMS = 100
MAX_VALUE_CHARS = 200
#: Relative shift of a column mean (in units of the old std) worth reporting.
MEAN_SHIFT_STD = 0.1
RELATIVE_STD_SHIFT = 0.1
NULL_RATE_SHIFT = 0.01
ROWS_SHIFT = 0.01

_SEED_KEYS = ("session_id", "seed", "random_state")
_LOWER_IS_BETTER = ("error", "loss", "mae", "mse", "rmse", "rmsle", "mape", "smape", "logloss", "log_loss", "brier")
_FEATURE_SETUP_KEYS = ("ignore_features", "numeric_features", "categorical_features", "date_features", "text_features")
HEURISTIC_NOTE = (
    "Heuristic ordering: dataset changes usually matter more than feature changes, "
    "which usually matter more than hyperparameter changes. It is not a causal attribution."
)
_MISSING = object()


def _clip(value: Any) -> Any:
    try:
        text = json.dumps(value, sort_keys=True, default=str)
    except (TypeError, ValueError):
        text = str(value)
    return value if len(text) <= MAX_VALUE_CHARS else text[:MAX_VALUE_CHARS] + "…"


def _num(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value) if math.isfinite(value) else None


def diff_mapping(a: dict[str, Any] | None, b: dict[str, Any] | None) -> dict[str, Any]:
    """Keys added, removed and changed (old/new) between two flat mappings."""
    a, b = a or {}, b or {}
    added = [{"key": k, "value": _clip(b[k])} for k in sorted(b.keys() - a.keys())]
    removed = [{"key": k, "value": _clip(a[k])} for k in sorted(a.keys() - b.keys())]
    changed = [
        {"key": k, "old": _clip(a[k]), "new": _clip(b[k])}
        for k in sorted(a.keys() & b.keys())
        if a[k] != b[k]
    ]
    return {
        "added": added[:MAX_ITEMS],
        "removed": removed[:MAX_ITEMS],
        "changed": changed[:MAX_ITEMS],
        "count": len(added) + len(removed) + len(changed),
    }


def _features(snap: dict[str, Any]) -> list[str] | None:
    for key in ("feature_columns", "features"):
        value = snap.get(key)
        if isinstance(value, list):
            return [str(v) for v in value]
    return None


def _dropped(snap: dict[str, Any]) -> set[str]:
    raw = (snap.get("setup_params") or {}).get("ignore_features")
    return {str(v) for v in raw} if isinstance(raw, list) else set()


def _feature_diff(sa: dict[str, Any], sb: dict[str, Any]) -> dict[str, Any]:
    fa, fb = _features(sa), _features(sb)
    if fa is not None and fb is not None:
        added, removed = sorted(set(fb) - set(fa)), sorted(set(fa) - set(fb))
        known = True
    else:
        # No stored column list: fall back to the ignored-features setting.
        da, db_ = _dropped(sa), _dropped(sb)
        added, removed = sorted(da - db_), sorted(db_ - da)  # un-ignored = added
        known = False
    pa, pb = sa.get("setup_params") or {}, sb.get("setup_params") or {}
    typed = diff_mapping(
        {k: pa.get(k) for k in _FEATURE_SETUP_KEYS if k in pa},
        {k: pb.get(k) for k in _FEATURE_SETUP_KEYS if k in pb},
    )
    return {
        "added": added[:MAX_ITEMS],
        "removed": removed[:MAX_ITEMS],
        "type_settings": typed,
        "column_list_available": known,
        "count": len(added) + len(removed) + typed["count"],
    }


def _stats(snap: dict[str, Any]) -> dict[str, Any] | None:
    stats = snap.get("dataset_stats")
    return stats if isinstance(stats, dict) else None


def _dataset_diff(sa: dict[str, Any], sb: dict[str, Any]) -> dict[str, Any]:
    stats_a, stats_b = _stats(sa), _stats(sb)
    rows_a = _num((stats_a or {}).get("rows")) or _num(sa.get("data_inline_rows")) or None
    rows_b = _num((stats_b or {}).get("rows")) or _num(sb.get("data_inline_rows")) or None
    out: dict[str, Any] = {
        "source_changed": (sa.get("data_source_id"), sa.get("sklearn_dataset"))
        != (sb.get("data_source_id"), sb.get("sklearn_dataset")),
        "version_changed": sa.get("dataset_version") != sb.get("dataset_version"),
        "rows": None,
        "null_rate": None,
        "columns": [],
        "stats_available": stats_a is not None and stats_b is not None,
    }
    if rows_a is not None and rows_b is not None:
        out["rows"] = {
            "old": int(rows_a),
            "new": int(rows_b),
            "delta": int(rows_b - rows_a),
            "relative": round((rows_b - rows_a) / rows_a, 4) if rows_a else None,
        }
    if stats_a is not None and stats_b is not None:
        na, nb = _num(stats_a.get("null_rate")), _num(stats_b.get("null_rate"))
        if na is not None and nb is not None:
            out["null_rate"] = {"old": na, "new": nb, "delta": round(nb - na, 6)}
        ca, cb = stats_a.get("columns") or {}, stats_b.get("columns") or {}
        cols = []
        for name in sorted(set(ca) & set(cb)):
            ma, mb = _num((ca[name] or {}).get("mean")), _num((cb[name] or {}).get("mean"))
            da, db_ = _num((ca[name] or {}).get("std")), _num((cb[name] or {}).get("std"))
            if ma is None or mb is None:
                continue
            scale = da if da else (abs(ma) or 1.0)
            shifted = abs(mb - ma) / scale >= MEAN_SHIFT_STD
            std_shift = bool(da and db_ is not None and abs(db_ - da) / da >= RELATIVE_STD_SHIFT)
            if shifted or std_shift:
                cols.append(
                    {"column": name, "mean": {"old": ma, "new": mb}, "std": {"old": da, "new": db_}}
                )
        out["columns"] = cols[:MAX_ITEMS]
    rows = out["rows"]
    out["changed"] = bool(
        out["source_changed"]
        or out["version_changed"]
        or (rows and rows["old"] and abs(rows["relative"] or 0) >= ROWS_SHIFT)
        or (rows and not rows["old"] and rows["delta"])
        or (out["null_rate"] and abs(out["null_rate"]["delta"]) >= NULL_RATE_SHIFT)
        or out["columns"]
    )
    return out


def _seed(snap: dict[str, Any]) -> Any:
    setup = snap.get("setup_params") or {}
    params = snap.get("plan_params") or {}
    for src in (params, setup):
        for key in _SEED_KEYS:
            if key in src:
                return src[key]
    return None


def _lower_is_better(metric: str) -> bool:
    name = metric.lower()
    return any(tok in name for tok in _LOWER_IS_BETTER)


def _metric_diff(a: dict[str, Any], b: dict[str, Any]) -> dict[str, Any]:
    ma, mb = a.get("metrics") or {}, b.get("metrics") or {}
    configured = (
        ((b.get("snapshot") or {}).get("plan_params") or {}).get("optimize")
        or ((a.get("snapshot") or {}).get("plan_params") or {}).get("optimize")
    )
    metric = configured if isinstance(configured, str) else None
    if metric is None or _num(ma.get(metric)) is None or _num(mb.get(metric)) is None:
        metric = next((k for k in mb if k in ma and _num(ma[k]) is not None and _num(mb[k]) is not None and k != "TT (Sec)"), None)
    if metric is None:
        return {"metric": None, "available": False}
    old, new = float(ma[metric]), float(mb[metric])
    delta = new - old
    lower = _lower_is_better(metric)
    better = (delta < 0) if lower else (delta > 0)
    return {
        "metric": metric,
        "available": True,
        "old": old,
        "new": new,
        "delta": round(delta, 10),
        "relative": round(delta / abs(old), 6) if old else None,
        "direction": "unchanged" if delta == 0 else ("improved" if better else "worsened"),
        "lower_is_better": lower,
    }


def _impact(
    dataset: dict[str, Any],
    features: dict[str, Any],
    hyper: dict[str, Any],
    config: dict[str, Any],
    seed: dict[str, Any],
    metric: dict[str, Any],
) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    if dataset["changed"]:
        bits = []
        if dataset["source_changed"] or dataset["version_changed"]:
            bits.append("the dataset source or version changed")
        if dataset["rows"] and dataset["rows"]["delta"]:
            bits.append(f"rows went from {dataset['rows']['old']} to {dataset['rows']['new']}")
        if dataset["null_rate"] and abs(dataset["null_rate"]["delta"]) >= NULL_RATE_SHIFT:
            bits.append("the share of missing values moved")
        if dataset["columns"]:
            bits.append(f"{len(dataset['columns'])} column distribution(s) shifted")
        items.append({"area": "dataset", "summary": "; ".join(bits).capitalize() + "."})
    if features["count"]:
        items.append(
            {
                "area": "features",
                "summary": f"{len(features['added'])} feature(s) added, {len(features['removed'])} removed, "
                f"{features['type_settings']['count']} feature type setting(s) changed.",
            }
        )
    if hyper["count"]:
        items.append(
            {"area": "hyperparameters", "summary": f"{hyper['count']} hyperparameter(s) differ."}
        )
    if config["count"]:
        items.append({"area": "config", "summary": f"{config['count']} other setting(s) differ."})
    if seed["changed"]:
        items.append({"area": "seed", "summary": "The random seed changed; small metric moves may be noise."})
    if metric.get("available") and metric["direction"] != "unchanged":
        for it in items:
            it["metric_direction"] = metric["direction"]
    for rank, it in enumerate(items, start=1):
        it["rank"] = rank
    return items


def diff_runs(a: dict[str, Any], b: dict[str, Any]) -> dict[str, Any]:
    """Compare run ``a`` (the base) with run ``b``.

    Each argument is ``{"snapshot": dict | None, "metrics": dict | None}``.
    """
    sa, sb = a.get("snapshot") or {}, b.get("snapshot") or {}
    hyper = diff_mapping(sa.get("plan_params"), sb.get("plan_params"))
    setup_a = {k: v for k, v in (sa.get("setup_params") or {}).items() if k not in _FEATURE_SETUP_KEYS and k not in _SEED_KEYS}
    setup_b = {k: v for k, v in (sb.get("setup_params") or {}).items() if k not in _FEATURE_SETUP_KEYS and k not in _SEED_KEYS}
    config = diff_mapping(
        {**{f"setup.{k}": v for k, v in setup_a.items()},
         **{k: sa.get(k) for k in ("task", "target", "plan", "model_id") if k in sa}},
        {**{f"setup.{k}": v for k, v in setup_b.items()},
         **{k: sb.get(k) for k in ("task", "target", "plan", "model_id") if k in sb}},
    )
    features = _feature_diff(sa, sb)
    dataset = _dataset_diff(sa, sb)
    sa_seed, sb_seed = _seed(sa), _seed(sb)
    seed = {"old": sa_seed, "new": sb_seed, "changed": sa_seed != sb_seed}
    metric = _metric_diff(a, b)
    return {
        "hyperparameters": hyper,
        "config": config,
        "features": features,
        "dataset": dataset,
        "seed": seed,
        "metric": metric,
        "impact": _impact(dataset, features, hyper, config, seed, metric),
        "impact_is_heuristic": True,
        "impact_note": HEURISTIC_NOTE,
        "identical": not (
            hyper["count"] or config["count"] or features["count"] or dataset["changed"] or seed["changed"]
        ),
    }
