"""Shapley-value explanations of single predictions for any model.

Value function (interventional): ``v(S) = mean_b f(x_S, b_~S)`` over background rows ``b``
(holdout rows of the model's own run). The Shapley value of feature ``j`` is its average
marginal contribution over all orders in which features are revealed. Three estimators:

- ``kernel``: the Shapley values are the solution of a weighted linear regression of
  ``v(z)`` on the coalition indicators ``z`` with the Shapley kernel weight
  ``(M - 1) / (C(M, |z|) |z| (M - |z|))`` under the efficiency constraint
  ``sum(phi) = f(x) - v(empty)`` (Lundberg & Lee, 2017). Every coalition is enumerated when
  ``2^M - 2`` fits the sample budget (exact Shapley values of ``v``); otherwise coalition sizes
  are drawn with probability proportional to ``(M - 1) / (s (M - s))`` and each subset is
  paired with its complement. Seeded: the same row gives the same answer.
- ``permutation``: random orders (each followed by its reverse), marginal contributions
  averaged; unbiased, additivity holds up to sampling noise (``additivity_gap``).
- ``tree``: exact Tree SHAP through the optional ``shap`` package for tree ensembles whose
  encoded columns map back to the raw inputs (see :mod:`pycaret_server.xai.tree`).

``auto`` = tree when it works, else kernel. Every model call is counted against a
:class:`Budget` (rows scored and wall time); the kernel sample size adapts to it.
"""

from __future__ import annotations

import itertools
import math
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import numpy as np

METHODS = ("auto", "kernel", "permutation", "tree")
MAX_KERNEL_SAMPLES = 2048
MIN_BACKGROUND = 5
DEFAULT_PERMUTATIONS = 10
EVAL_CHUNK = 20_000


class ExplainError(Exception):
    """A coded failure of an explanation (``explain_too_costly``, ``explain_timeout``, ...)."""

    def __init__(self, code: str, message: str, **params: Any) -> None:
        super().__init__(message)
        self.code = code
        self.params = params


@dataclass
class Budget:
    """Model rows and seconds an explanation request may spend."""

    max_evals: int
    max_seconds: float
    used: int = 0
    started: float = field(default_factory=time.monotonic)

    def remaining(self) -> int:
        return max(0, self.max_evals - self.used)

    def spend(self, n: int) -> None:
        if self.used + n > self.max_evals:
            raise ExplainError(
                "explain_too_costly",
                "explaining these rows needs more model evaluations than allowed",
                max_evals=self.max_evals,
            )
        if time.monotonic() - self.started > self.max_seconds:
            raise ExplainError(
                "explain_timeout",
                "the explanation took longer than allowed",
                seconds=self.max_seconds,
            )
        self.used += n


def _hybrids(x: np.ndarray, background: np.ndarray, masks: np.ndarray) -> np.ndarray:
    """Rows ``(K * n_b, M)``: x on the features in each mask, background values elsewhere."""
    k, n_b = len(masks), len(background)
    out = np.where(masks[:, None, :], x[None, None, :], background[None, :, :])
    return out.reshape(k * n_b, background.shape[1])


def coalition_values(
    f: Callable[[np.ndarray], np.ndarray],
    x: np.ndarray,
    background: np.ndarray,
    masks: np.ndarray,
    budget: Budget,
) -> np.ndarray:
    """``v(z)`` for each mask (mean model output over the background hybrids)."""
    n_b = len(background)
    vals = np.empty(len(masks), dtype=float)
    per_chunk = max(1, EVAL_CHUNK // max(1, n_b))
    for start in range(0, len(masks), per_chunk):
        chunk = masks[start : start + per_chunk]
        budget.spend(len(chunk) * n_b)
        out = np.asarray(f(_hybrids(x, background, chunk)), dtype=float)
        vals[start : start + len(chunk)] = np.nanmean(out.reshape(len(chunk), n_b), axis=1)
    return vals


def _kernel_weight(m: int, s: int) -> float:
    return (m - 1) / (math.comb(m, s) * s * (m - s))


def kernel_coalitions(m: int, n_samples: int, seed: int) -> tuple[np.ndarray, np.ndarray, bool]:
    """``(masks, weights, exact)`` for KernelSHAP over ``m`` features."""
    if m <= 1:
        return np.zeros((0, m), dtype=bool), np.zeros(0), True
    if 2**m - 2 <= n_samples:
        masks, weights = [], []
        for s in range(1, m):
            w = _kernel_weight(m, s)
            for combo in itertools.combinations(range(m), s):
                z = np.zeros(m, dtype=bool)
                z[list(combo)] = True
                masks.append(z)
                weights.append(w)
        return np.array(masks), np.array(weights), True
    rng = np.random.RandomState(seed)
    sizes = np.arange(1, m)
    p = np.array([(m - 1) / (s * (m - s)) for s in sizes])
    p = p / p.sum()
    seen: dict[bytes, int] = {}
    masks_l: list[np.ndarray] = []
    counts: list[float] = []
    pairs = max(1, n_samples // 2)
    for _ in range(pairs):
        s = int(rng.choice(sizes, p=p))
        z = np.zeros(m, dtype=bool)
        z[rng.choice(m, size=s, replace=False)] = True
        for cand in (z, ~z):
            key = cand.tobytes()
            if key in seen:
                counts[seen[key]] += 1.0
            else:
                seen[key] = len(masks_l)
                masks_l.append(cand)
                counts.append(1.0)
    return np.array(masks_l), np.array(counts), False


def _solve_kernel(
    masks: np.ndarray, weights: np.ndarray, values: np.ndarray, fx: float, base: float
) -> np.ndarray:
    """Weighted least squares with ``sum(phi) = fx - base`` (last feature eliminated)."""
    m = masks.shape[1]
    total = fx - base
    if m == 1:
        return np.array([total])
    z = masks.astype(float)
    y = values - base - z[:, -1] * total
    X = z[:, :-1] - z[:, [-1]]
    sw = np.sqrt(weights)
    A = X * sw[:, None]
    b = y * sw
    # A tiny ridge keeps rank-deficient sampled designs solvable without moving full-rank ones.
    lhs = A.T @ A + 1e-10 * np.eye(m - 1)
    beta = np.linalg.solve(lhs, A.T @ b)
    return np.append(beta, total - beta.sum())


def kernel_samples_for(m: int, n_rows: int, n_b: int, budget: Budget) -> int:
    """Coalitions per row that fit the budget (at least ``2M + 2``, at most 2048)."""
    if m <= 1:
        return 0
    full = 2**m - 2 if m < 31 else MAX_KERNEL_SAMPLES + 1
    want = min(MAX_KERNEL_SAMPLES, full)
    per_row = budget.remaining() // max(1, n_rows * n_b) - 2  # f(x) and v(empty)
    return int(min(want, max(per_row, 0)))


def explain_kernel(
    f: Callable[[np.ndarray], np.ndarray],
    rows: np.ndarray,
    background: np.ndarray,
    budget: Budget,
    *,
    seed: int = 0,
    n_samples: int | None = None,
) -> list[dict[str, Any]]:
    """KernelSHAP for each row of ``rows`` (object matrix)."""
    m = rows.shape[1]
    background = _fit_background(m, len(rows), background, budget)
    n_b = len(background)
    budget.spend(n_b)
    base = float(np.nanmean(f(background)))
    n = kernel_samples_for(m, len(rows), n_b, budget) if n_samples is None else n_samples
    if m > 1 and n < 2 * m + 2 and n < 2**m - 2:
        raise ExplainError(
            "explain_too_costly",
            "explaining these rows needs more model evaluations than allowed",
            max_evals=budget.max_evals,
        )
    masks, weights, exact = kernel_coalitions(m, n, seed)
    budget.spend(len(rows))
    fxs = np.asarray(f(rows), dtype=float)
    out = []
    for i, x in enumerate(rows):
        fx = float(fxs[i])
        if m == 1:
            phi = np.array([fx - base])
        else:
            vals = coalition_values(f, x, background, masks, budget)
            phi = _solve_kernel(masks, weights, vals, fx, base)
        out.append(
            {
                "method": "kernel",
                "value": fx,
                "base_value": base,
                "phi": phi,
                "exact": exact,
                "samples": int(len(masks)),
                "background_rows": n_b,
                "additivity_gap": float(abs(base + phi.sum() - fx)),
            }
        )
    return out


def explain_permutation(
    f: Callable[[np.ndarray], np.ndarray],
    rows: np.ndarray,
    background: np.ndarray,
    budget: Budget,
    *,
    seed: int = 0,
    n_permutations: int = DEFAULT_PERMUTATIONS,
) -> list[dict[str, Any]]:
    """Sampled permutation Shapley values (each order also walked in reverse)."""
    m = rows.shape[1]
    background = _fit_background(m, len(rows), background, budget, per_feature=n_permutations)
    n_b = len(background)
    budget.spend(n_b)
    base = float(np.nanmean(f(background)))
    budget.spend(len(rows))
    fxs = np.asarray(f(rows), dtype=float)
    rng = np.random.RandomState(seed)
    half = max(1, n_permutations // 2)
    orders = []
    for _ in range(half):
        o = rng.permutation(m)
        orders.extend([o, o[::-1]])
    out = []
    for i, x in enumerate(rows):
        masks = []
        for o in orders:
            z = np.zeros(m, dtype=bool)
            for j in o[:-1]:  # the empty and full coalitions are base and f(x)
                z = z.copy()
                z[j] = True
                masks.append(z)
        vals = coalition_values(f, x, background, np.array(masks), budget) if m > 1 else []
        phi = np.zeros(m)
        k = 0
        fx = float(fxs[i])
        for o in orders:
            prev = base
            for pos, j in enumerate(o):
                cur = fx if pos == m - 1 else float(vals[k])
                if pos < m - 1:
                    k += 1
                phi[j] += cur - prev
                prev = cur
        phi /= len(orders)
        out.append(
            {
                "method": "permutation",
                "value": fx,
                "base_value": base,
                "phi": phi,
                "exact": False,
                "samples": len(orders),
                "background_rows": n_b,
                "additivity_gap": float(abs(base + phi.sum() - fx)),
            }
        )
    return out


def _fit_background(
    m: int, n_rows: int, background: np.ndarray, budget: Budget, *, per_feature: int = 2
) -> np.ndarray:
    """Shrink the background (down to ``MIN_BACKGROUND`` rows) until the minimum work fits."""
    n_b = len(background)
    need = max(2 * m + 2, per_feature * m) if m > 1 else 1
    while n_b > MIN_BACKGROUND and n_rows * n_b * (need + 2) > budget.remaining():
        n_b = max(MIN_BACKGROUND, n_b // 2)
    return background[:n_b]


def explain(
    md: Any,
    rows: np.ndarray,
    *,
    cls: str | None,
    method: str = "auto",
    budget: Budget,
    background_rows: int = 30,
    seed: int = 0,
) -> list[dict[str, Any]]:
    """Explain ``rows`` (object matrix in ``md.features`` order) of a :class:`ModelData`.

    Returns one dict per row: ``method``, ``value``, ``base_value``, ``class``,
    ``contributions`` ``{feature: phi}`` and the bookkeeping fields of the estimator.
    """
    from pycaret_server.xai.context import output_fn, predict_labels

    if method not in METHODS:
        raise ExplainError(
            "explain_bad_method", f"unknown method {method!r}", methods=list(METHODS)
        )
    if md.task == "classification" and cls is not None and cls not in (md.ctx.classes or []):
        raise ExplainError("explain_bad_class", f"{cls!r} is not a class of this model", value=cls)
    if md.task == "classification" and cls is None:
        # No class asked for: each row is explained for the class the model predicts for it.
        budget.spend(len(rows))
        labels = [str(v) for v in predict_labels(md.ctx, rows)]
        out: list[dict[str, Any] | None] = [None] * len(rows)
        for label in sorted(set(labels)):
            idx = [i for i, v in enumerate(labels) if v == label]
            part = explain(
                md,
                rows[idx],
                cls=label,
                method=method,
                budget=budget,
                background_rows=background_rows,
                seed=seed,
            )
            for i, r in zip(idx, part, strict=True):
                out[i] = r
        return [r for r in out if r is not None]
    features = md.features
    background = md.background(background_rows, seed=seed)
    results: list[dict[str, Any]] | None = None
    if method in ("auto", "tree"):
        from pycaret_server.xai.tree import explain_tree

        results = explain_tree(md, rows, background, cls=cls, budget=budget)
        if results is None and method == "tree":
            method = "kernel"
    if results is None:
        f = output_fn(md.ctx, cls)
        if method == "permutation":
            results = explain_permutation(f, rows, background, budget, seed=seed)
        else:
            results = explain_kernel(f, rows, background, budget, seed=seed)
    for r in results:
        phi = r.pop("phi")
        r["class"] = cls
        r["contributions"] = {f: float(v) for f, v in zip(features, phi, strict=True)}
    return results


def top_contributions(
    contributions: dict[str, float], row: dict[str, Any] | None, top: int
) -> list[dict[str, Any]]:
    """Largest ``top`` contributions by absolute size, then one ``(other)`` entry for the rest."""
    from pycaret_server.whatif.engine import _clean

    ranked = sorted(contributions.items(), key=lambda kv: (-abs(kv[1]), kv[0]))
    out = [
        {"feature": f, "value": _clean((row or {}).get(f)), "contribution": float(c)}
        for f, c in ranked[:top]
    ]
    rest = ranked[top:]
    if rest:
        out.append(
            {
                "feature": "(other)",
                "value": None,
                "contribution": float(sum(c for _, c in rest)),
                "features": len(rest),
            }
        )
    return out
