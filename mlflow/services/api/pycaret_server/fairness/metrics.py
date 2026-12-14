"""Group metrics and disparity measures, by hand-checkable arithmetic.

Everything takes plain arrays; nothing here knows about pipelines or the API.
A group with fewer than ``MIN_GROUP_ROWS`` rows is listed but never compared:
no conclusion is drawn from it.
"""

from __future__ import annotations

import re
from typing import Any

import numpy as np
import pandas as pd

MIN_GROUP_ROWS = 30  # below this a group is shown but never compared
LIMITED_GROUP_ROWS = 100  # below this the numbers are shaky: say so
MIN_CELL_ROWS = 10  # real positives (or negatives) a group needs for TPR (or FPR)
MAX_GROUPS = 12
OTHER = "(other)"
MISSING = "(missing)"

#: ``kind`` "max": the value is a gap, ok when <= ``ok``, review when <= ``review``.
#: ``kind`` "min": the value is a ratio, ok when >= ``ok``, review when >= ``review``.
THRESHOLDS: dict[str, dict[str, Any]] = {
    "demographic_parity_difference": {"kind": "max", "ok": 0.10, "review": 0.20},
    "demographic_parity_ratio": {"kind": "min", "ok": 0.80, "review": 0.60},
    "equal_opportunity_difference": {"kind": "max", "ok": 0.10, "review": 0.20},
    "equalized_odds_difference": {"kind": "max", "ok": 0.10, "review": 0.20},
    "error_rate_gap": {"kind": "max", "ok": 0.05, "review": 0.10},
    "mean_error_gap": {"kind": "max", "ok": 0.25, "review": 0.50},
    "error_ratio": {"kind": "max", "ok": 1.25, "review": 1.50},
}

AGE_BANDS = [18, 25, 35, 45, 55, 65]
_AGE_NAME = re.compile(r"(^|[^a-z])(age|edad)([^a-z]|$)", re.I)


# ───────────────────────────────────────────────────────────── grouping


def looks_like_age(name: str) -> bool:
    return bool(_AGE_NAME.search(str(name)))


def band_labels(cuts: list[float]) -> list[str]:
    """Names of the bands cut at ``cuts``: ``<18``, ``18-24``, ..., ``65+``."""
    if all(float(c).is_integer() for c in cuts):
        c = [int(x) for x in cuts]
        mid = [f"{a}-{b - 1}" for a, b in zip(c, c[1:], strict=False)]
        return [f"<{c[0]}", *mid, f"{c[-1]}+"]
    mid = [f"[{a:g}, {b:g})" for a, b in zip(cuts, cuts[1:], strict=False)]
    return [f"<{cuts[0]:g}", *mid, f">={cuts[-1]:g}"]


def assign_groups(
    series: pd.Series, name: str, bins: list[float] | None = None, max_groups: int = MAX_GROUPS
) -> tuple[pd.Series, dict[str, Any]]:
    """Group label (text) of every row, and how the groups were made.

    A numeric column named like an age is banded; any other numeric column with
    many values goes to quartiles; ``bins`` (cut points) win over both.
    """
    numeric = pd.api.types.is_numeric_dtype(series) and not pd.api.types.is_bool_dtype(series)
    info: dict[str, Any] = {"kind": "categories"}
    if numeric and (bins or looks_like_age(name) or series.nunique(dropna=True) > max_groups):
        cuts: list[float] = []
        if bins:
            cuts = sorted({float(b) for b in bins})
            info = {"kind": "custom_bins"}
        elif looks_like_age(name):
            cuts = [float(b) for b in AGE_BANDS]
            info = {"kind": "age_bands"}
        if cuts:
            labels = band_labels(cuts)
            cut = pd.cut(series, [-np.inf, *cuts, np.inf], right=False, labels=labels)
            info["bands"] = labels
            return cut.astype(object).where(cut.notna(), MISSING).astype(str), info
        try:
            q = pd.qcut(series, q=4, duplicates="drop")
            out = q.astype(object).where(q.notna(), MISSING).astype(str)
            return out, {"kind": "quartiles"}
        except Exception:  # noqa: BLE001
            pass
    out = series.astype(object).where(series.notna(), MISSING).astype(str)
    counts = out.value_counts()
    if len(counts) > max_groups:
        keep = set(counts.index[: max_groups - 1])
        out = out.where(out.isin(keep), OTHER)
        info = {"kind": "top_groups"}
    return out, info


# ───────────────────────────────────────────────────────── group metrics


def _rate(num: float, den: float) -> float | None:
    return float(num) / float(den) if den else None


def classification_groups(
    groups: Any, y_pos: np.ndarray, pred_pos: np.ndarray, correct: np.ndarray
) -> list[dict[str, Any]]:
    """Per group: size, positive rate, selection rate, accuracy, TPR, FPR, precision.

    ``y_pos`` / ``pred_pos`` say whether the real / predicted answer is the
    positive class; ``correct`` whether the prediction is right (for more than
    two classes that is more than "positive or not").
    """
    g = np.asarray(groups, dtype=object)
    rows = []
    for value in pd.unique(g):
        m = g == value
        n = int(m.sum())
        yp, pp, ok = y_pos[m], pred_pos[m], correct[m]
        n_pos, n_neg = int(yp.sum()), int((~yp).sum())
        tp, fp = int((yp & pp).sum()), int((~yp & pp).sum())
        rows.append(
            {
                "value": str(value),
                "n": n,
                "n_actual_pos": n_pos,
                "n_actual_neg": n_neg,
                "positive_rate": _rate(n_pos, n),
                "selection_rate": _rate(int(pp.sum()), n),
                "accuracy": _rate(int(ok.sum()), n),
                "tpr": _rate(tp, n_pos),
                "fpr": _rate(fp, n_neg),
                "precision": _rate(tp, tp + fp),
                "small": n < MIN_GROUP_ROWS,
                "limited": MIN_GROUP_ROWS <= n < LIMITED_GROUP_ROWS,
            }
        )
    rows.sort(key=lambda r: (-r["n"], r["value"]))
    return rows


def regression_groups(groups: Any, y_true: Any, y_pred: Any) -> list[dict[str, Any]]:
    """Per group: size, mean actual, mean predicted, mean error (pred - real), MAE."""
    g = np.asarray(groups, dtype=object)
    truth = np.asarray(y_true, dtype=float)
    pred = np.asarray(y_pred, dtype=float)
    err = pred - truth
    rows = []
    for value in pd.unique(g):
        m = g == value
        n = int(m.sum())
        rows.append(
            {
                "value": str(value),
                "n": n,
                "mean_actual": float(truth[m].mean()),
                "mean_predicted": float(pred[m].mean()),
                "mean_error": float(err[m].mean()),
                "mae": float(np.abs(err[m]).mean()),
                "small": n < MIN_GROUP_ROWS,
                "limited": MIN_GROUP_ROWS <= n < LIMITED_GROUP_ROWS,
            }
        )
    rows.sort(key=lambda r: (-r["n"], r["value"]))
    return rows


# ─────────────────────────────────────────────────────────── disparity


def verdict(metric: str, value: float | None) -> str:
    """``ok`` / ``review`` / ``risk`` (``unknown`` without a value)."""
    if value is None:
        return "unknown"
    t = THRESHOLDS[metric]
    if t["kind"] == "max":
        return "ok" if value <= t["ok"] else "review" if value <= t["review"] else "risk"
    return "ok" if value >= t["ok"] else "review" if value >= t["review"] else "risk"


def _spread(rows: list[dict[str, Any]], key: str) -> dict[str, Any] | None:
    """Largest and smallest of ``key`` over ``rows`` (None values skipped)."""
    have = [r for r in rows if r.get(key) is not None]
    if len(have) < 2:
        return None
    hi = max(have, key=lambda r: r[key])
    lo = min(have, key=lambda r: r[key])
    return {"hi": hi, "lo": lo, "gap": hi[key] - lo[key], "n_groups": len(have)}


def _entry(metric: str, value: float | None, hi: Any, lo: Any, n_groups: int) -> dict[str, Any]:
    return {
        "value": value,
        "verdict": verdict(metric, value),
        "threshold": dict(THRESHOLDS[metric]),
        "highest": hi,
        "lowest": lo,
        "groups_compared": n_groups,
    }


def classification_disparities(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """The fairness gaps over the groups large enough to compare."""
    elig = [r for r in rows if not r["small"]]
    out: dict[str, Any] = {}
    sel = _spread(elig, "selection_rate")
    if sel is not None:
        hi, lo = sel["hi"], sel["lo"]
        ratio = lo["selection_rate"] / hi["selection_rate"] if hi["selection_rate"] > 0 else 1.0
        n = sel["n_groups"]
        out["demographic_parity_difference"] = _entry(
            "demographic_parity_difference", sel["gap"], hi["value"], lo["value"], n
        )
        out["demographic_parity_ratio"] = _entry(
            "demographic_parity_ratio", ratio, hi["value"], lo["value"], n
        )
        out["demographic_parity_ratio"]["four_fifths_pass"] = ratio >= 0.8
    tpr = _spread([r for r in elig if r["n_actual_pos"] >= MIN_CELL_ROWS], "tpr")
    fpr = _spread([r for r in elig if r["n_actual_neg"] >= MIN_CELL_ROWS], "fpr")
    if tpr is not None:
        out["equal_opportunity_difference"] = _entry(
            "equal_opportunity_difference",
            tpr["gap"],
            tpr["hi"]["value"],
            tpr["lo"]["value"],
            tpr["n_groups"],
        )
    spreads = [(s["gap"], name, s) for name, s in (("tpr", tpr), ("fpr", fpr)) if s is not None]
    if spreads:
        gap, name, s = max(spreads, key=lambda x: x[0])
        out["equalized_odds_difference"] = _entry(
            "equalized_odds_difference", gap, s["hi"]["value"], s["lo"]["value"], s["n_groups"]
        )
        out["equalized_odds_difference"]["driven_by"] = name
    err = [dict(r, error_rate=None if r["accuracy"] is None else 1 - r["accuracy"]) for r in elig]
    es = _spread(err, "error_rate")
    if es is not None:
        out["error_rate_gap"] = _entry(
            "error_rate_gap", es["gap"], es["hi"]["value"], es["lo"]["value"], es["n_groups"]
        )
    return out


def regression_disparities(rows: list[dict[str, Any]], overall_mae: float | None) -> dict[str, Any]:
    """Bias gap (mean signed error, in units of the typical error) and error ratio."""
    elig = [r for r in rows if not r["small"]]
    out: dict[str, Any] = {}
    me = _spread(elig, "mean_error")
    if me is not None and overall_mae and overall_mae > 0:
        out["mean_error_gap"] = _entry(
            "mean_error_gap",
            me["gap"] / overall_mae,
            me["hi"]["value"],
            me["lo"]["value"],
            me["n_groups"],
        )
        out["mean_error_gap"]["absolute_gap"] = me["gap"]
    mae = _spread(elig, "mae")
    if mae is not None:
        low = mae["lo"]["mae"]
        ratio = mae["hi"]["mae"] / low if low > 0 else None
        out["error_ratio"] = _entry(
            "error_ratio", ratio, mae["hi"]["value"], mae["lo"]["value"], mae["n_groups"]
        )
    return out


def overall_verdict(disparities: dict[str, Any]) -> str:
    seen = {d["verdict"] for d in disparities.values()}
    for v in ("risk", "review", "ok"):
        if v in seen:
            return v
    return "unknown"


# ─────────────────────────────────────────────── per-group thresholds


def per_group_threshold_whatif(
    groups: Any, y_pos: np.ndarray, proba_pos: np.ndarray, pred_pos: np.ndarray
) -> dict[str, Any]:
    """What would change if each group had its own threshold (two classes only).

    Each group large enough gets the cut-off at which it is selected as often as
    everybody is today. This only describes the effect; nothing is applied.
    """
    g = np.asarray(groups, dtype=object)
    n = len(g)
    target = float(pred_pos.mean()) if n else 0.0
    new_pred = pred_pos.copy()
    cuts: dict[str, float | None] = {}
    for value in pd.unique(g):
        m = g == value
        k = int(m.sum())
        if k < MIN_GROUP_ROWS:
            cuts[str(value)] = None
            continue
        want = int(round(target * k))
        p = np.sort(proba_pos[m])[::-1]
        cut = float(p[want - 1]) if want > 0 else float(np.nextafter(p[0], np.inf))
        cuts[str(value)] = cut
        new_pred[m] = proba_pos[m] >= cut
    before = classification_groups(g, y_pos, pred_pos, pred_pos == y_pos)
    after = classification_groups(g, y_pos, new_pred, new_pred == y_pos)
    d_before, d_after = classification_disparities(before), classification_disparities(after)

    def val(d: dict[str, Any], key: str) -> float | None:
        return d[key]["value"] if key in d else None

    return {
        "target_selection_rate": target,
        "groups": [
            {
                "value": r["value"],
                "threshold": cuts.get(r["value"]),
                "selection_rate": r["selection_rate"],
                "tpr": r["tpr"],
                "fpr": r["fpr"],
                "accuracy": r["accuracy"],
            }
            for r in after
        ],
        "accuracy_before": float((pred_pos == y_pos).mean()) if n else None,
        "accuracy_after": float((new_pred == y_pos).mean()) if n else None,
        "demographic_parity_difference_before": val(d_before, "demographic_parity_difference"),
        "demographic_parity_difference_after": val(d_after, "demographic_parity_difference"),
        "equal_opportunity_difference_before": val(d_before, "equal_opportunity_difference"),
        "equal_opportunity_difference_after": val(d_after, "equal_opportunity_difference"),
        "applied": False,
    }
