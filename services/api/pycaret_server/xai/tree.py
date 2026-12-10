"""Exact Tree SHAP for tree ensembles, through the optional ``shap`` package (MIT).

Used only when every condition holds, otherwise :func:`explain_tree` returns ``None`` and the
caller falls back to KernelSHAP:

- ``shap`` is importable (it is an optional extra, not a server dependency);
- the last pipeline step is a tree model and the steps before it are a transformer;
- every encoded column name maps back to one raw input (the name itself, ``<raw>_<level>``
  of a one-hot encoder, or ``<prefix>__<raw>...`` of a column transformer);
- the result is additive in the explained output: ``base + sum(contributions)`` equals the
  model's own output for the row within ``ADDITIVITY_TOL`` (so a wrong mapping, a link
  function or a calibrated wrapper is never reported as Tree SHAP).

Contributions of the encoded columns of one raw input are summed.
"""

from __future__ import annotations

import logging
from typing import Any

import numpy as np

_log = logging.getLogger(__name__)

ADDITIVITY_TOL = 1e-3
_TREE_HINTS = (
    "tree",
    "forest",
    "gradientboosting",
    "histgradient",
    "xgb",
    "lgbm",
    "lightgbm",
    "catboost",
)


def is_tree_estimator(est: Any) -> bool:
    name = type(est).__name__.lower()
    return any(h in name for h in _TREE_HINTS)


def map_encoded(names: list[str], features: list[str]) -> list[str] | None:
    """Raw input of each encoded column, or ``None`` when one cannot be mapped."""
    by_len = sorted(features, key=len, reverse=True)
    out: list[str] = []
    for name in names:
        n = str(name)
        bare = n.split("__", 1)[1] if "__" in n else n
        hit = None
        for f in by_len:
            if bare == f or bare.startswith(f + "_"):
                hit = f
                break
        if hit is None:
            return None
        out.append(hit)
    return out


def explain_tree(
    md: Any, rows: np.ndarray, background: np.ndarray, *, cls: str | None, budget: Any
) -> list[dict[str, Any]] | None:
    """Tree SHAP results for ``rows`` or ``None`` when it does not apply (see the module doc)."""
    try:
        import shap  # type: ignore[import-not-found]
    except ImportError:
        return None
    from pycaret_server.serving import conform_input
    from pycaret_server.xai.context import output_fn, typed_frame

    ctx = md.ctx
    pipe = ctx.pipe
    steps = getattr(pipe, "steps", None)
    if not steps or len(steps) < 2:
        return None
    est = steps[-1][1]
    if not is_tree_estimator(est):
        return None
    try:
        pre = pipe[:-1]
        x_frame = conform_input(pipe, typed_frame(ctx, rows))
        b_frame = conform_input(pipe, typed_frame(ctx, background))
        Xt = pre.transform(x_frame)
        Bt = pre.transform(b_frame)
        names = list(getattr(Xt, "columns", []))
        if not names and hasattr(pre, "get_feature_names_out"):
            names = [str(n) for n in pre.get_feature_names_out()]
        mapping = map_encoded(names, md.features) if names else None
        if mapping is None:
            return None
        Xa = np.asarray(Xt, dtype=float)
        Ba = np.asarray(Bt, dtype=float)
        if ctx.task == "classification":
            explainer = shap.TreeExplainer(
                est, data=Ba, feature_perturbation="interventional", model_output="probability"
            )
        else:
            explainer = shap.TreeExplainer(est, data=Ba, feature_perturbation="interventional")
        budget.spend(len(rows) * len(background))
        values = explainer.shap_values(Xa, check_additivity=False)
        expected = explainer.expected_value
        j = 0
        if ctx.task == "classification":
            if not ctx.classes or cls not in ctx.classes:
                return None
            j = ctx.classes.index(cls)
            if isinstance(values, list):
                values = values[j]
            else:
                arr = np.asarray(values)
                values = arr[:, :, j] if arr.ndim == 3 else arr
                if arr.ndim == 2 and len(ctx.classes) == 2 and j == 0:
                    values = -arr  # single-output binary models explain the second class
            exp = np.atleast_1d(np.asarray(expected, dtype=float))
            base = float(exp[j] if len(exp) > j else (1 - exp[0] if j == 0 else exp[0]))
        else:
            values = np.asarray(values)
            base = float(np.atleast_1d(np.asarray(expected, dtype=float))[0])
        values = np.asarray(values, dtype=float)
        if values.shape != (len(rows), len(mapping)):
            return None
        budget.spend(len(rows))
        fx = output_fn(ctx, cls)(rows)
        out = []
        for i in range(len(rows)):
            phi = dict.fromkeys(md.features, 0.0)
            for col, raw in enumerate(mapping):
                phi[raw] += float(values[i, col])
            arr = np.array([phi[f] for f in md.features])
            gap = abs(base + arr.sum() - float(fx[i]))
            if not np.isfinite(gap) or gap > ADDITIVITY_TOL:
                return None
            out.append(
                {
                    "method": "tree",
                    "value": float(fx[i]),
                    "base_value": base,
                    "phi": arr,
                    "exact": True,
                    "samples": 0,
                    "background_rows": len(background),
                    "additivity_gap": float(gap),
                }
            )
        return out
    except Exception:  # noqa: BLE001 - Tree SHAP is best effort, kernel answers otherwise
        _log.info("tree SHAP not applicable", exc_info=True)
        return None
