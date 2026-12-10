"""Per-feature statistics and drift of a feature view.

Statistics describe the values the online store holds after a refresh (one
row per entity). Drift compares those values with the view's baseline (the
values of its first refresh) using the deployment monitor's scoring
(``drift_monitor._score_features``: PSI for numbers, frequency PSI for
categories), so a feature drifts here exactly when it would drift there.
"""

from __future__ import annotations

import random
from typing import Any

from pycaret_server.featstore.definition import jsonable

#: Values kept per feature as the drift reference, and compared per refresh.
SAMPLE_VALUES = 1000
#: Fewer values than this on either side: drift is "insufficient data".
MIN_DRIFT_VALUES = 30
#: PSI at or above this marks a feature as drifted (same default as deployments).
DRIFT_PSI = 0.2


def _sample(values: list[Any], n: int = SAMPLE_VALUES, seed: int = 0) -> list[Any]:
    if len(values) <= n:
        return values
    return random.Random(seed).sample(values, n)


def feature_values(frame: Any, features: list[dict[str, Any]]) -> dict[str, list[Any]]:
    """Non-null JSON values per feature (numbers stay numbers for PSI)."""
    out: dict[str, list[Any]] = {}
    for f in features:
        name = f["name"]
        if name not in frame:
            continue
        vals = [jsonable(v) for v in frame[name].tolist()]
        out[name] = [v for v in vals if v is not None]
    return out


def compute_stats(frame: Any, features: list[dict[str, Any]]) -> dict[str, Any]:
    """``{"rows": n, "features": {name: {...}}}`` for the given rows."""
    import pandas as pd

    n = int(len(frame))
    stats: dict[str, Any] = {}
    for f in features:
        name = f["name"]
        if name not in frame:
            continue
        col = frame[name]
        nulls = int(col.isna().sum())
        entry: dict[str, Any] = {
            "dtype": f.get("dtype"),
            "count": n - nulls,
            "nulls": nulls,
            "null_share": round(nulls / n, 4) if n else 0.0,
            "distinct": int(col.nunique(dropna=True)),
        }
        num = pd.to_numeric(col, errors="coerce") if f.get("dtype") in ("int", "float") else None
        if num is not None and num.notna().any():
            q = num.quantile([0.05, 0.25, 0.5, 0.75, 0.95])
            entry.update(
                kind="numeric",
                min=jsonable(num.min()),
                max=jsonable(num.max()),
                mean=jsonable(round(float(num.mean()), 6)),
                std=jsonable(round(float(num.std()), 6)) if num.notna().sum() > 1 else None,
                quantiles={str(k): jsonable(v) for k, v in q.items()},
            )
        else:
            top = col.dropna().astype(str).value_counts().head(5)
            entry.update(
                kind="categorical",
                top=[{"value": str(k)[:80], "count": int(v)} for k, v in top.items()],
            )
        stats[name] = entry
    return {"rows": n, "features": stats}


def baseline_from(frame: Any, features: list[dict[str, Any]]) -> dict[str, list[Any]]:
    """The drift reference kept on the view: a sample of each feature's values."""
    return {k: _sample(v) for k, v in feature_values(frame, features).items()}


def drift(baseline: dict[str, list[Any]] | None, frame: Any, features: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Per-feature drift of ``frame`` against ``baseline``; ``None`` without a baseline."""
    if not baseline:
        return None
    from pycaret_server.drift_monitor import _score_features

    current = {k: _sample(v, seed=1) for k, v in feature_values(frame, features).items()}
    scored, _scores = _score_features(
        baseline, current, lambda a, b: a >= MIN_DRIFT_VALUES and b >= MIN_DRIFT_VALUES
    )
    out: dict[str, Any] = {}
    for name, entry in scored.items():
        psi = entry.get("psi")
        out[name] = {**entry, "drifted": psi is not None and psi >= DRIFT_PSI}
    return {
        "threshold": DRIFT_PSI,
        "features": out,
        "drifted": sorted(k for k, v in out.items() if v["drifted"]),
    }
