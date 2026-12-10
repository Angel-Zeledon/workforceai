"""Partial dependence (PDP), individual conditional expectation (ICE) and global importance.

PDP of feature ``j`` at value ``v`` = mean over holdout rows of the model output with ``j``
set to ``v``; each ICE line is one row's curve. Centred ICE subtracts each line's value at the
first grid point so the shapes can be compared. The 2-way PDP is the same average over a grid
of two features (a heatmap). Numbers use an even grid between the 5th and 95th percentile of
the training data (plus the observed extremes); categories use the levels the what-if profile
keeps. Global importance for any model = mean absolute Shapley value over holdout rows.
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np

from pycaret_server.xai.shapley import Budget, ExplainError, explain

MAX_GRID = 40
MAX_GRID_2D = 12
MAX_ICE_ROWS = 50
MAX_PDP_ROWS = 200
MAX_PDP_ROWS_2D = 100
IMPORTANCE_ROWS = 60


def _feature(md: Any, name: Any) -> dict[str, Any]:
    prof = md.ctx.profiles.get(name) if isinstance(name, str) else None
    if prof is None:
        raise ExplainError(
            "explain_unknown_feature",
            f"{str(name)[:200]!r} is not an input of this model",
            feature=str(name)[:200],
        )
    if prof["kind"] == "other":
        raise ExplainError(
            "explain_feature_not_plottable",
            f"{name} cannot be varied for a dependence plot",
            feature=name,
        )
    return prof


def grid_for(prof: dict[str, Any], n: int) -> list[Any]:
    """Grid of values for one feature profile."""
    if prof["kind"] == "number":
        lo, hi = float(prof.get("p05", prof["min"])), float(prof.get("p95", prof["max"]))
        if hi <= lo:
            lo, hi = float(prof["min"]), float(prof["max"])
        if hi <= lo:
            return [lo]
        pts = [lo + (hi - lo) * i / (n - 1) for i in range(n)] if n > 1 else [lo]
        if prof.get("integer"):
            return sorted({int(round(p)) for p in pts})
        return pts
    return list(prof.get("choices") or [])[:n]


def _rows(md: Any, n: int, seed: int) -> np.ndarray:
    vals = md.values()
    if len(vals) <= n:
        return vals
    idx = np.sort(np.random.RandomState(seed).choice(len(vals), size=n, replace=False))
    return vals[idx]


def _cls(md: Any, cls: str | None) -> str | None:
    if md.task != "classification":
        return None
    classes = md.ctx.classes or []
    if cls is None:
        return classes[-1] if classes else None
    if cls not in classes:
        raise ExplainError("explain_bad_class", f"{cls!r} is not a class of this model", value=cls)
    return cls


def _clean_list(values: np.ndarray) -> list[float | None]:
    return [None if not math.isfinite(float(v)) else round(float(v), 6) for v in values]


def partial_dependence(
    md: Any,
    feature: Any,
    *,
    cls: str | None = None,
    grid_points: int = 20,
    ice_rows: int = 30,
    centered: bool = False,
    budget: Budget,
    seed: int = 0,
) -> dict[str, Any]:
    """PDP + ICE lines for one feature."""
    from pycaret_server.whatif.engine import _clean
    from pycaret_server.xai.context import output_fn

    prof = _feature(md, feature)
    cls = _cls(md, cls)
    grid = grid_for(prof, max(2, min(MAX_GRID, int(grid_points))))
    rows = _rows(md, MAX_PDP_ROWS, seed)
    n_ice = max(0, min(MAX_ICE_ROWS, int(ice_rows), len(rows)))
    j = md.features.index(feature)
    batch = np.repeat(rows[None, :, :], len(grid), axis=0)
    for g, v in enumerate(grid):
        batch[g, :, j] = v
    flat = batch.reshape(len(grid) * len(rows), len(md.features))
    budget.spend(len(flat))
    out = np.asarray(output_fn(md.ctx, cls)(flat), dtype=float).reshape(len(grid), len(rows))
    pdp = np.nanmean(out, axis=1)
    ice = out[:, :n_ice].T  # (rows, grid)
    if centered and len(grid):
        ice = ice - ice[:, [0]]
    return {
        "feature": feature,
        "kind": prof["kind"],
        "class": cls,
        "grid": [_clean(v) for v in grid],
        "pdp": _clean_list(pdp),
        "ice": [_clean_list(line) for line in ice],
        "centered": bool(centered),
        "rows": int(len(rows)),
        "ice_rows": n_ice,
    }


def partial_dependence_2d(
    md: Any,
    feature: Any,
    feature2: Any,
    *,
    cls: str | None = None,
    grid_points: int = 10,
    budget: Budget,
    seed: int = 0,
) -> dict[str, Any]:
    """Average model output over a grid of two features (heatmap)."""
    from pycaret_server.whatif.engine import _clean
    from pycaret_server.xai.context import output_fn

    if feature == feature2:
        raise ExplainError("explain_same_feature", "pick two different features")
    p1, p2 = _feature(md, feature), _feature(md, feature2)
    cls = _cls(md, cls)
    n = max(2, min(MAX_GRID_2D, int(grid_points)))
    g1, g2 = grid_for(p1, n), grid_for(p2, n)
    rows = _rows(md, MAX_PDP_ROWS_2D, seed)
    j1, j2 = md.features.index(feature), md.features.index(feature2)
    cells = [(a, b) for a in g1 for b in g2]
    batch = np.repeat(rows[None, :, :], len(cells), axis=0)
    for c, (a, b) in enumerate(cells):
        batch[c, :, j1] = a
        batch[c, :, j2] = b
    flat = batch.reshape(len(cells) * len(rows), len(md.features))
    budget.spend(len(flat))
    out = np.asarray(output_fn(md.ctx, cls)(flat), dtype=float).reshape(len(cells), len(rows))
    means = np.nanmean(out, axis=1).reshape(len(g1), len(g2))
    return {
        "feature": feature,
        "feature2": feature2,
        "class": cls,
        "grid": [_clean(v) for v in g1],
        "grid2": [_clean(v) for v in g2],
        "values": [_clean_list(r) for r in means],
        "rows": int(len(rows)),
    }


def global_importance(
    md: Any,
    *,
    cls: str | None = None,
    rows: int = IMPORTANCE_ROWS,
    budget: Budget,
    seed: int = 0,
    method: str = "auto",
) -> dict[str, Any]:
    """Mean |Shapley| (and mean signed Shapley) per input over a holdout sample, any model."""
    cls = _cls(md, cls)
    sample = _rows(md, max(5, min(IMPORTANCE_ROWS, int(rows))), seed + 1)
    results = explain(
        md, sample, cls=cls, method=method, budget=budget, background_rows=20, seed=seed
    )
    feats = md.features
    abs_mean = {f: float(np.mean([abs(r["contributions"][f]) for r in results])) for f in feats}
    mean = {f: float(np.mean([r["contributions"][f] for r in results])) for f in feats}
    total = sum(abs_mean.values()) or 1.0
    ranked = sorted(feats, key=lambda f: (-abs_mean[f], f))
    return {
        "class": cls,
        "method": results[0]["method"] if results else method,
        "rows": len(results),
        "features": [
            {
                "feature": f,
                "mean_abs": round(abs_mean[f], 6),
                "mean": round(mean[f], 6),
                "share": round(abs_mean[f] / total, 6),
            }
            for f in ranked
        ],
    }
