"""Decision optimizer: money per threshold, the best threshold and the plain summary.

Pure functions of the holdout labels and the model's scores plus the person's
own numbers. The web app runs the same formulas (``impactMath.ts``) so the
screen and the stored decision agree; what the server stores (and the PDF and
the prediction ``decision`` read) is computed here, from the holdout only.

Per period, with ``N`` cases, prevalence ``p``, catch rate ``tpr`` and false
alarm rate ``fpr`` of a rule, ``s`` = success rate of the action, ``V`` = value
of catching a real positive, ``C`` = cost of acting on one case, ``M`` = cost
of a miss and ``T`` = value of a correct "no action"::

    net = N*p*tpr*(s*V - C) - N*(1-p)*fpr*C - N*p*(1-tpr)*M + N*(1-p)*(1-fpr)*T

A capacity caps how many cases the rule may act on per period.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np

#: Currencies the calculator offers (kept in step with the web app).
CURRENCIES = ("USD", "EUR", "GBP", "MXN", "COP", "ARS", "CLP", "PEN", "BRL")
#: Largest number accepted for any amount or count (keeps sums finite).
MAX_AMOUNT = 1e12
#: Threshold above any probability: "act on nobody".
NOBODY = 1.01
_EPS = 1e-9


@dataclass(frozen=True)
class Values:
    """What each outcome is worth, per case (money) and per period (counts)."""

    cases: float
    value: float = 0.0
    act_cost: float = 0.0
    miss_cost: float = 0.0
    tn_value: float = 0.0
    success: float = 1.0
    capacity: float | None = None


def net_value(v: Values, prevalence: float, tpr: float, fpr: float) -> float:
    n, p = v.cases, prevalence
    return (
        n * p * tpr * (v.success * v.value - v.act_cost)
        - n * (1 - p) * fpr * v.act_cost
        - n * p * (1 - tpr) * v.miss_cost
        + n * (1 - p) * (1 - fpr) * v.tn_value
    )


def _clean_scores(score: Any) -> np.ndarray:
    return np.nan_to_num(np.asarray(score, dtype=float), nan=0.0, posinf=1.0, neginf=0.0)


def rank_counts(is_positive: Any, score: Any) -> dict[str, Any]:
    """Counts when acting on the top 1%, 2% ... 100% of the holdout by score.

    The threshold of each step is the score of its last row, cut to four
    decimals downwards so that row still passes; the counts are exact at that
    threshold (ties act together), so they never disagree with a threshold cut.
    """
    pos = np.asarray(is_positive, dtype=bool)
    s = _clean_scores(score)
    n = len(s)
    pcts: list[int] = []
    thresholds: list[float] = []
    if n:
        order = np.sort(s)[::-1]
        for k in range(1, 101):
            m = max(1, int(round(n * k / 100)))
            cut = float(np.floor(order[min(m, n) - 1] * 1e4) / 1e4)
            if thresholds and cut == thresholds[-1]:
                continue
            pcts.append(k)
            thresholds.append(cut)
    t = np.asarray(thresholds, dtype=float)
    pos_sorted, neg_sorted = np.sort(s[pos]), np.sort(s[~pos])
    tp = len(pos_sorted) - np.searchsorted(pos_sorted, t, side="left")
    fp = len(neg_sorted) - np.searchsorted(neg_sorted, t, side="left")
    return {
        "pct": pcts,
        "thresholds": [float(x) for x in t],
        "tp": [int(x) for x in tp],
        "fp": [int(x) for x in fp],
    }


def counts_at(is_positive: Any, score: Any, threshold: float) -> tuple[int, int]:
    """``(tp, fp)`` when acting on every row scored at or above ``threshold``."""
    pos = np.asarray(is_positive, dtype=bool)
    hit = _clean_scores(score) >= threshold
    return int((hit & pos).sum()), int((hit & ~pos).sum())


def candidates(counts: dict[str, Any]) -> list[tuple[float, int, int]]:
    """Every ``(threshold, tp, fp)`` the optimizer may pick: the grid plus the top-% steps."""
    seen: dict[float, tuple[int, int]] = {}
    for t, tp, fp in zip(counts["thresholds"], counts["tp"], counts["fp"], strict=True):
        seen.setdefault(round(float(t), 4), (int(tp), int(fp)))
    rank = counts.get("rank") or {}
    for t, tp, fp in zip(
        rank.get("thresholds", []), rank.get("tp", []), rank.get("fp", []), strict=True
    ):
        seen.setdefault(round(float(t), 4), (int(tp), int(fp)))
    return [(t, *seen[t]) for t in sorted(seen)]


def _point(v: Values, n_pos: int, n_neg: int, t: float, tp: int, fp: int) -> dict[str, Any]:
    total = n_pos + n_neg
    tpr = tp / n_pos
    fpr = fp / n_neg if n_neg else 0.0
    share = (tp + fp) / total
    return {
        "threshold": t,
        "tpr": tpr,
        "fpr": fpr,
        "share": share,
        "contacts": share * v.cases,
        "net": net_value(v, n_pos / total, tpr, fpr),
    }


def recommend(counts: dict[str, Any], v: Values) -> dict[str, Any] | None:
    """The threshold with the highest net that fits the capacity (``None``: no positives).

    On a tie the lower threshold (acting on more cases) wins. With a capacity
    smaller than every candidate acts on, "act on nobody" is the answer.
    """
    n_pos, n_neg = int(counts["n_pos"]), int(counts["n_neg"])
    if n_pos <= 0:
        return None
    pts = [_point(v, n_pos, n_neg, t, tp, fp) for t, tp, fp in candidates(counts)]
    cap = v.capacity if v.capacity and v.capacity > 0 else None
    ok = [p for p in pts if cap is None or p["contacts"] <= cap + _EPS]
    if not ok:
        ok = [_point(v, n_pos, n_neg, NOBODY, 0, 0)]
    best = ok[0]
    for p in ok[1:]:
        if p["net"] > best["net"] + _EPS:
            best = p
    return best


def summarize(
    n_pos: int, n_neg: int, tp: int, fp: int, threshold: float, v: Values, best: dict[str, Any]
) -> dict[str, Any]:
    """Everything the report and the screen say about one chosen threshold."""
    total = n_pos + n_neg
    p = n_pos / total
    chosen = _point(v, n_pos, n_neg, threshold, tp, fp)
    pos, neg = v.cases * p, v.cases * (1 - p)
    acted = tp + fp
    capped = bool(v.capacity and v.capacity > 0)
    return {
        "n_pos": n_pos,
        "n_neg": n_neg,
        "prevalence": p,
        "threshold": threshold,
        "net": chosen["net"],
        "share": chosen["share"],
        "contacts": chosen["contacts"],
        "people": {
            "tp": pos * chosen["tpr"],
            "fn": pos * (1 - chosen["tpr"]),
            "fp": neg * chosen["fpr"],
            "tn": neg * (1 - chosen["fpr"]),
        },
        "of_100_contacted_real": (100.0 * tp / acted) if acted else None,
        "of_100_real_reached": 100.0 * chosen["tpr"],
        "nothing": net_value(v, p, 0.0, 0.0),
        "everyone": net_value(v, p, 1.0, 1.0),
        "everyone_fits_capacity": not (capped and v.cases > (v.capacity or 0)),
        "recommended": {"threshold": best["threshold"], "net": best["net"]},
        "capacity_binding": capped and chosen["contacts"] >= (v.capacity or 0) - 1e-6,
    }


def clean_values(raw: dict[str, Any]) -> Values:
    """Validated :class:`Values` from a request body (finite, non-negative numbers).

    Raises ``ValueError`` naming the bad field.
    """

    def num(key: str, default: float = 0.0) -> float:
        x = raw.get(key, default)
        if x is None:
            return default
        if isinstance(x, bool) or not isinstance(x, (int, float)):
            raise ValueError(key)
        x = float(x)
        if not np.isfinite(x) or x < 0 or x > MAX_AMOUNT:
            raise ValueError(key)
        return x

    cases = num("cases")
    if cases <= 0:
        raise ValueError("cases")
    pct = num("success_pct", 100.0)
    if pct > 100:
        raise ValueError("success_pct")
    cap = num("capacity")
    return Values(
        cases=cases,
        value=num("value"),
        act_cost=num("act_cost"),
        miss_cost=num("miss_cost"),
        tn_value=num("tn_value"),
        success=pct / 100.0,
        capacity=cap if cap > 0 else None,
    )
