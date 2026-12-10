"""Per-row contributions toward the adverse outcome, computed in batches.

Model-agnostic: the whole fitted pipeline is called on *hybrid rows* (some inputs
from the person, the rest from a reference row), so contributions are per RAW
input, which is what a reason code table maps. The scale is P(adverse).

Methods (``METHODS``):

``shapley``
    Sampled permutation Shapley values, interventional, against the reference
    population. Contributions add up to ``f(x) - mean f(reference draws)``.
    Seeded: the same row gives the same answer whatever else is in the batch.
``occlusion``
    ``f(x) - mean f(x with one input replaced by each reference value)``.
``points_below_max``
    ``f(x) - min f(...)``: how much lower the adverse probability would be if the
    input had its best value seen in the reference (scorecard reading).
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd
from fastapi import status

from pycaret_server.errors import ApiError

METHODS = ("shapley", "occlusion", "points_below_max")
N_PERMUTATIONS = 8
N_OCCLUSION_REFERENCES = 25
CHUNK_ROWS = 8192
SEED = 20261209


@dataclass
class Reference:
    """The baseline population: raw input rows and the model's adverse score for each."""

    X: pd.DataFrame
    scores: np.ndarray
    info: dict[str, Any]


def positive_index(pipe: Any, positive: str) -> int:
    """Column of ``predict_proba`` that holds the positive class ``positive``."""
    classes = [str(c) for c in getattr(pipe, "classes_", [])]
    if not hasattr(pipe, "predict_proba") or not classes:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "reasoncodes_needs_probabilities",
            "reason codes need a model that gives probabilities",
        )
    if positive not in classes:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "reasoncodes_needs_probabilities",
            "reason codes need a model that gives probabilities",
        )
    return classes.index(positive)


def adverse_score(pipe: Any, X: pd.DataFrame, positive: str, adverse: str) -> np.ndarray:
    """P(adverse outcome) of each row: P(positive) when ``adverse == "yes"``, else its complement."""
    idx = positive_index(pipe, positive)
    try:
        proba = np.asarray(pipe.predict_proba(X), dtype=float)
    except Exception as exc:  # noqa: BLE001
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "reasoncodes_scoring_failed",
            f"the model could not score the rows: {exc}",
            exc=exc,
        ) from exc
    p = proba[:, idx]
    return p if adverse == "yes" else 1.0 - p


def estimate_evals(method: str, n_rows: int, n_features: int, n_reference: int) -> int:
    """Model evaluations a call to :func:`contributions` will make (rows scored, not calls)."""
    if n_rows <= 0 or n_features <= 0:
        return 0
    if method == "shapley":
        return n_rows * N_PERMUTATIONS * max(n_features - 1, 0) + n_rows
    return n_rows * n_features * min(N_OCCLUSION_REFERENCES, max(n_reference, 1)) + n_rows


class Budget:
    """A cap on rows scored and on wall-clock time, shared by every step of one request."""

    def __init__(self, max_evals: int, max_seconds: float) -> None:
        self.max_evals = int(max_evals)
        self.max_seconds = float(max_seconds)
        self.deadline = time.monotonic() + self.max_seconds
        self.used = 0

    def check_plan(self, planned: int) -> None:
        if self.used + planned > self.max_evals:
            raise ApiError(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "reasoncodes_too_costly",
                f"this would score {self.used + planned:,} model evaluations, more than the {self.max_evals:,} allowed",
                evals=self.used + planned,
                max=self.max_evals,
            )

    def tick(self, rows: int) -> None:
        self.used += rows
        if time.monotonic() > self.deadline:
            raise ApiError(
                status.HTTP_504_GATEWAY_TIMEOUT,
                "reasoncodes_timeout",
                f"computing the reasons took longer than {self.max_seconds:g} seconds",
                seconds=self.max_seconds,
            )


def _columns(df: pd.DataFrame, feats: list[str]) -> dict[str, np.ndarray]:
    return {f: df[f].to_numpy() for f in feats}


def _frame(
    xc: dict[str, np.ndarray],
    bc: dict[str, np.ndarray],
    feats: list[str],
    mask: np.ndarray,
    x_idx: np.ndarray,
    b_idx: np.ndarray,
) -> pd.DataFrame:
    data = {}
    for j, f in enumerate(feats):
        data[f] = np.where(mask[:, j], xc[f][x_idx], bc[f][b_idx])
    return pd.DataFrame(data, columns=feats)


def _score(
    pipe: Any, frame: pd.DataFrame, positive: str, adverse: str, budget: Budget
) -> np.ndarray:
    out = np.empty(len(frame), dtype=float)
    for lo in range(0, len(frame), CHUNK_ROWS):
        part = frame.iloc[lo : lo + CHUNK_ROWS]
        out[lo : lo + len(part)] = adverse_score(pipe, part, positive, adverse)
        budget.tick(len(part))
    return out


def contributions(
    pipe: Any,
    X: pd.DataFrame,
    ref: Reference,
    *,
    positive: str,
    adverse: str,
    method: str,
    budget: Budget,
    seed: int = SEED,
) -> tuple[np.ndarray, np.ndarray]:
    """``(contrib, f_x)``: an ``(n_rows, n_features)`` matrix in the column order of ``X``, and each row's adverse score."""
    feats = [str(c) for c in X.columns]
    n, n_feat = len(X), len(feats)
    if method not in METHODS:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "reasoncodes_bad_table",
            "the method is not valid",
            detail="method",
        )
    if n == 0 or n_feat == 0:
        return np.zeros((n, n_feat)), np.zeros(n)
    if len(ref.X) == 0:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "reasoncodes_no_reference",
            "there is no reference population to compare with",
        )
    budget.check_plan(estimate_evals(method, n, n_feat, len(ref.X)))
    X = X.reset_index(drop=True)
    xc = _columns(X, feats)
    bc = _columns(ref.X.reset_index(drop=True)[feats], feats)
    f_x = _score(pipe, X, positive, adverse, budget)
    rng = np.random.default_rng(seed)
    contrib = np.zeros((n, n_feat))
    if method == "shapley":
        _shapley(pipe, xc, bc, ref, feats, n, f_x, contrib, positive, adverse, budget, rng)
    else:
        _single(pipe, xc, bc, ref, feats, n, f_x, contrib, positive, adverse, budget, rng, method)
    return contrib, f_x


def _shapley(
    pipe: Any,
    xc: dict[str, np.ndarray],
    bc: dict[str, np.ndarray],
    ref: Reference,
    feats: list[str],
    n: int,
    f_x: np.ndarray,
    contrib: np.ndarray,
    positive: str,
    adverse: str,
    budget: Budget,
    rng: np.random.Generator,
) -> None:
    n_feat = len(feats)
    perms = N_PERMUTATIONS
    orders = np.empty((perms, n_feat), dtype=int)
    for p in range(perms):
        # Antithetic pairs: every second order is the reverse of the one before it.
        orders[p] = orders[p - 1][::-1] if p % 2 else rng.permutation(n_feat)
    n_ref = len(ref.X)
    ref_idx = rng.choice(n_ref, size=perms, replace=perms > n_ref)
    f_ref = ref.scores[ref_idx]
    pos = np.empty_like(orders)
    for p in range(perms):
        pos[p, orders[p]] = np.arange(n_feat)
    step = max(1, CHUNK_ROWS // perms)
    for lo in range(0, n, step):
        rows = np.arange(lo, min(n, lo + step))
        x_idx = np.repeat(rows, perms)
        p_idx = np.tile(np.arange(perms), len(rows))
        b_idx = ref_idx[p_idx]
        prev = f_ref[p_idx]
        for k in range(1, n_feat + 1):
            if k < n_feat:
                mask = pos[p_idx] < k
                cur = _score(
                    pipe, _frame(xc, bc, feats, mask, x_idx, b_idx), positive, adverse, budget
                )
            else:
                cur = f_x[x_idx]
            feat_j = orders[p_idx, k - 1]
            np.add.at(contrib, (x_idx, feat_j), (cur - prev) / perms)
            prev = cur


def _single(
    pipe: Any,
    xc: dict[str, np.ndarray],
    bc: dict[str, np.ndarray],
    ref: Reference,
    feats: list[str],
    n: int,
    f_x: np.ndarray,
    contrib: np.ndarray,
    positive: str,
    adverse: str,
    budget: Budget,
    rng: np.random.Generator,
    method: str,
) -> None:
    n_ref = len(ref.X)
    k = min(N_OCCLUSION_REFERENCES, n_ref)
    ref_idx = rng.choice(n_ref, size=k, replace=False)
    step = max(1, CHUNK_ROWS // k)
    n_feat = len(feats)
    for lo in range(0, n, step):
        rows = np.arange(lo, min(n, lo + step))
        x_idx = np.repeat(rows, k)
        b_idx = np.tile(ref_idx, len(rows))
        for j in range(n_feat):
            mask = np.ones((len(x_idx), n_feat), dtype=bool)
            mask[:, j] = False
            s = _score(
                pipe, _frame(xc, bc, feats, mask, x_idx, b_idx), positive, adverse, budget
            ).reshape(len(rows), k)
            base = s.mean(axis=1) if method == "occlusion" else s.min(axis=1)
            contrib[rows, j] = f_x[rows] - base
