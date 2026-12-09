"""The measures of a validation report, as plain numpy functions.

Every function takes arrays and returns JSON-ready numbers (rounded, no NaN):
discrimination (AUC, Gini, KS, PR-AUC), calibration by score band
(Hosmer-Lemeshow and a binomial test per band), rank ordering across
deciles, PSI / CSI with development-sample bins, and segment tables.
Nothing here loads data or a model.
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np
import pandas as pd

#: Score bands of the calibration and rank-ordering tables.
N_BANDS = 10
#: PSI bins for numeric values (deciles of the development sample).
PSI_BINS = 10
#: Floor of a bin share in PSI, so an empty bin does not give an infinite value.
PSI_EPS = 1e-4
#: Categorical levels kept in a CSI table (the rest share "(other)").
MAX_LEVELS = 10
#: A segment group is measured only with this many rows and both classes.
MIN_SEGMENT_ROWS = 50
MIN_SEGMENT_CLASS = 5
MISSING = "(missing)"
OTHER = "(other)"


def num(x: Any, digits: int = 6) -> float | None:
    """A finite float rounded to ``digits``, else ``None``."""
    try:
        f = float(x)
    except (TypeError, ValueError):
        return None
    return round(f, digits) if math.isfinite(f) else None


# ---------------------------------------------------------- discrimination


def auc(y: np.ndarray, score: np.ndarray) -> float | None:
    """ROC AUC of a 0/1 ``y`` against ``score``; ``None`` with one class."""
    y = np.asarray(y, dtype=bool)
    if y.all() or not y.any():
        return None
    from sklearn.metrics import roc_auc_score

    return num(roc_auc_score(y, np.asarray(score, dtype=float)))


def gini(auc_value: float | None) -> float | None:
    return None if auc_value is None else num(2 * auc_value - 1)


def ks(y: np.ndarray, score: np.ndarray) -> dict[str, float | None]:
    """Kolmogorov-Smirnov: max(TPR - FPR) and the score where it happens."""
    y = np.asarray(y, dtype=bool)
    if y.all() or not y.any():
        return {"ks": None, "score_at_max": None}
    from sklearn.metrics import roc_curve

    fpr, tpr, thr = roc_curve(y, np.asarray(score, dtype=float))
    gap = tpr - fpr
    i = int(np.argmax(gap))
    at = thr[i]
    if not math.isfinite(float(at)):  # sklearn's first threshold is +inf
        at = float(np.max(score))
    return {"ks": num(gap[i]), "score_at_max": num(at)}


def pr_auc(y: np.ndarray, score: np.ndarray) -> dict[str, float | None]:
    """Average precision of the positive class, the base rate and their ratio (lift)."""
    y = np.asarray(y, dtype=bool)
    base = float(y.mean()) if len(y) else 0.0
    if y.all() or not y.any():
        return {"pr_auc": None, "base_rate": num(base), "lift": None}
    from sklearn.metrics import average_precision_score

    ap = float(average_precision_score(y, np.asarray(score, dtype=float)))
    return {"pr_auc": num(ap), "base_rate": num(base), "lift": num(ap / base) if base > 0 else None}


# ------------------------------------------------------------- score bands


def band_edges(score: np.ndarray, n: int = N_BANDS) -> np.ndarray:
    """Quantile edges of ``score`` (unique, open at both ends)."""
    s = np.asarray(score, dtype=float)
    s = s[np.isfinite(s)]
    if len(s) == 0:
        return np.array([-np.inf, np.inf])
    inner = np.unique(np.quantile(s, np.linspace(0, 1, n + 1)[1:-1]))
    return np.concatenate([[-np.inf], inner, [np.inf]])


def _bands(score: np.ndarray, n: int) -> tuple[np.ndarray, np.ndarray]:
    edges = band_edges(score, n)
    idx = np.clip(np.searchsorted(edges, np.asarray(score, dtype=float), side="left") - 1, 0, len(edges) - 2)
    return idx, edges


def calibration(y: np.ndarray, score: np.ndarray, n: int = N_BANDS) -> dict[str, Any]:
    """Expected (mean score) vs observed rate per score band, Hosmer-Lemeshow and binomial tests.

    Bands are ordered from the highest scores (band 1) to the lowest, as a
    credit validator reads them. ``hl_p`` uses ``bands - 2`` degrees of freedom.
    """
    from scipy import stats

    y = np.asarray(y, dtype=float)
    s = np.clip(np.asarray(score, dtype=float), 0.0, 1.0)
    idx, edges = _bands(s, n)
    rows: list[dict[str, Any]] = []
    chi2 = 0.0
    used = 0
    for b in range(len(edges) - 2, -1, -1):
        m = idx == b
        k = int(m.sum())
        if k == 0:
            continue
        expected = float(s[m].mean())
        observed = float(y[m].mean())
        positives = int(y[m].sum())
        p_band = None
        if 0.0 < expected < 1.0:
            p_band = float(stats.binomtest(positives, k, expected).pvalue)
            chi2 += (positives - k * expected) ** 2 / (k * expected * (1 - expected))
            used += 1
        rows.append(
            {
                "band": len(rows) + 1,
                "score_from": num(s[m].min()),
                "score_to": num(s[m].max()),
                "n": k,
                "positives": positives,
                "expected_rate": num(expected),
                "observed_rate": num(observed),
                "binomial_p": num(p_band),
                "flag": p_band is not None and p_band < 0.05,
            }
        )
    dof = used - 2
    hl_p = float(stats.chi2.sf(chi2, dof)) if dof > 0 else None
    expected_all = float(s.mean()) if len(s) else None
    observed_all = float(y.mean()) if len(y) else None
    ratio = (
        observed_all / expected_all if expected_all and observed_all is not None and expected_all > 0 else None
    )
    return {
        "bands": rows,
        "hl_chi2": num(chi2) if dof > 0 else None,
        "hl_dof": dof if dof > 0 else None,
        "hl_p": num(hl_p),
        "expected_rate": num(expected_all),
        "observed_rate": num(observed_all),
        "ratio": num(ratio),
        "ratio_gap": num(abs(ratio - 1)) if ratio is not None else None,
    }


def rank_ordering(y: np.ndarray, score: np.ndarray, n: int = N_BANDS) -> dict[str, Any]:
    """Outcome rate (or mean) per score decile, highest scores first; count of breaks.

    A break is a decile whose rate is higher than the decile above it (a
    higher-score decile must hold a higher rate for a model that ranks).
    """
    y = np.asarray(y, dtype=float)
    s = np.asarray(score, dtype=float)
    idx, edges = _bands(s, n)
    rows: list[dict[str, Any]] = []
    for b in range(len(edges) - 2, -1, -1):
        m = idx == b
        k = int(m.sum())
        if k == 0:
            continue
        rows.append(
            {
                "decile": len(rows) + 1,
                "score_from": num(s[m].min()),
                "score_to": num(s[m].max()),
                "n": k,
                "rate": num(y[m].mean()),
                "mean_score": num(s[m].mean()),
                "break": False,
            }
        )
    breaks = 0
    for prev, cur in zip(rows, rows[1:], strict=False):
        if prev["rate"] is not None and cur["rate"] is not None and cur["rate"] > prev["rate"]:
            cur["break"] = True
            breaks += 1
    return {"deciles": rows, "breaks": breaks}


# ---------------------------------------------------------------- stability


def _shares(counts: np.ndarray) -> np.ndarray:
    total = counts.sum()
    shares = counts / total if total > 0 else np.zeros_like(counts, dtype=float)
    return np.maximum(shares, PSI_EPS)


def _psi_value(e: np.ndarray, a: np.ndarray) -> float:
    return float(np.sum((a - e) * np.log(a / e)))


def psi_numeric(dev: np.ndarray, cur: np.ndarray, bins: int = PSI_BINS) -> dict[str, Any] | None:
    """PSI with decile bins of the development sample; missing values get their own bin."""
    d = pd.to_numeric(pd.Series(dev), errors="coerce").to_numpy(dtype=float)
    c = pd.to_numeric(pd.Series(cur), errors="coerce").to_numpy(dtype=float)
    if len(d) == 0 or len(c) == 0:
        return None
    d_ok, c_ok = d[np.isfinite(d)], c[np.isfinite(c)]
    if len(d_ok) == 0:
        return None
    edges = band_edges(d_ok, bins)
    d_idx = np.clip(np.searchsorted(edges, d_ok, side="left") - 1, 0, len(edges) - 2)
    c_idx = np.clip(np.searchsorted(edges, c_ok, side="left") - 1, 0, len(edges) - 2)
    k = len(edges) - 1
    d_counts = np.bincount(d_idx, minlength=k).astype(float)
    c_counts = np.bincount(c_idx, minlength=k).astype(float)
    labels = [f"{_edge(edges[i])} - {_edge(edges[i + 1])}" for i in range(k)]
    d_miss, c_miss = len(d) - len(d_ok), len(c) - len(c_ok)
    if d_miss or c_miss:
        d_counts = np.append(d_counts, d_miss)
        c_counts = np.append(c_counts, c_miss)
        labels.append(MISSING)
    return _psi_table(labels, d_counts, c_counts)


def _edge(v: float) -> str:
    if v == -np.inf:
        return "-inf"
    if v == np.inf:
        return "+inf"
    return f"{v:.4g}"


def psi_categorical(dev: Any, cur: Any) -> dict[str, Any] | None:
    """PSI over the development sample's top levels, the rest pooled as "(other)"."""
    d = pd.Series(dev).astype(object).where(pd.Series(dev).notna(), MISSING).astype(str)
    c = pd.Series(cur).astype(object).where(pd.Series(cur).notna(), MISSING).astype(str)
    if len(d) == 0 or len(c) == 0:
        return None
    top = list(d.value_counts().index[:MAX_LEVELS])
    d = d.where(d.isin(top), OTHER)
    c = c.where(c.isin(top), OTHER)
    labels = top + ([OTHER] if (d == OTHER).any() or (c == OTHER).any() else [])
    d_counts = np.array([(d == lv).sum() for lv in labels], dtype=float)
    c_counts = np.array([(c == lv).sum() for lv in labels], dtype=float)
    return _psi_table(labels, d_counts, c_counts)


def _psi_table(labels: list[str], d_counts: np.ndarray, c_counts: np.ndarray) -> dict[str, Any]:
    e, a = _shares(d_counts), _shares(c_counts)
    parts = (a - e) * np.log(a / e)
    return {
        "psi": num(_psi_value(e, a)),
        "bins": [
            {
                "bin": str(lab)[:60],
                "dev_share": num(d_counts[i] / max(d_counts.sum(), 1)),
                "cur_share": num(c_counts[i] / max(c_counts.sum(), 1)),
                "contribution": num(parts[i]),
            }
            for i, lab in enumerate(labels)
        ],
    }


def is_numeric(s: pd.Series) -> bool:
    return pd.api.types.is_numeric_dtype(s) and not pd.api.types.is_bool_dtype(s)


def psi_column(dev: pd.Series, cur: pd.Series) -> dict[str, Any] | None:
    """PSI of one column, numeric (deciles) or categorical (levels)."""
    if is_numeric(dev) and dev.nunique(dropna=True) > MAX_LEVELS:
        return psi_numeric(dev.to_numpy(), cur.to_numpy())
    return psi_categorical(dev, cur)


# ----------------------------------------------------------------- segments


def segment_groups(series: pd.Series) -> tuple[pd.Series, str]:
    """Group labels of a segment column: quartiles for numeric, top levels otherwise."""
    s = series
    if is_numeric(s) and s.nunique(dropna=True) > MAX_LEVELS:
        try:
            labels = pd.qcut(s, q=4, duplicates="drop").astype(str)
            labels = labels.where(s.notna(), MISSING)
            return labels, "quartiles"
        except (ValueError, TypeError):
            pass
    text = s.astype(object).where(s.notna(), MISSING).astype(str)
    top = list(text.value_counts().index[:MAX_LEVELS])
    return text.where(text.isin(top), OTHER), "levels"


def classification_segments(labels: pd.Series, y: np.ndarray, score: np.ndarray) -> list[dict[str, Any]]:
    out = []
    lab = labels.to_numpy(dtype=object)
    for value in pd.unique(lab):
        m = lab == value
        n = int(m.sum())
        pos = int(np.asarray(y)[m].sum())
        measured = n >= MIN_SEGMENT_ROWS and min(pos, n - pos) >= MIN_SEGMENT_CLASS
        out.append(
            {
                "group": str(value)[:60],
                "n": n,
                "positives": pos,
                "rate": num(pos / n) if n else None,
                "mean_score": num(np.asarray(score)[m].mean()) if n else None,
                "auc": auc(np.asarray(y)[m], np.asarray(score)[m]) if measured else None,
                "ks": ks(np.asarray(y)[m], np.asarray(score)[m])["ks"] if measured else None,
                "measured": measured,
            }
        )
    out.sort(key=lambda g: -g["n"])
    return out


def regression_segments(labels: pd.Series, y: np.ndarray, pred: np.ndarray) -> list[dict[str, Any]]:
    out = []
    lab = labels.to_numpy(dtype=object)
    for value in pd.unique(lab):
        m = lab == value
        n = int(m.sum())
        measured = n >= MIN_SEGMENT_ROWS
        err = np.abs(np.asarray(pred)[m] - np.asarray(y)[m])
        out.append(
            {
                "group": str(value)[:60],
                "n": n,
                "mean_actual": num(np.asarray(y)[m].mean()) if n else None,
                "mean_predicted": num(np.asarray(pred)[m].mean()) if n else None,
                "mae": num(err.mean()) if n else None,
                "measured": measured,
            }
        )
    out.sort(key=lambda g: -g["n"])
    return out


def r2(y: np.ndarray, pred: np.ndarray) -> float | None:
    y, pred = np.asarray(y, dtype=float), np.asarray(pred, dtype=float)
    ss = float(((y - y.mean()) ** 2).sum()) if len(y) else 0.0
    return num(1 - float(((y - pred) ** 2).sum()) / ss) if ss > 0 else None
