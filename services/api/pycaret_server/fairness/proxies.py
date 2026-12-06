"""Features that stand in for a protected attribute (proxies).

A feature is a proxy when, on the holdout, knowing it tells you much about the
group a person belongs to. Association is Cramer's V for categories and the
correlation ratio (eta) for numbers: both run from 0 (unrelated) to 1.
"""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd

PROXY_MODERATE = 0.40
PROXY_STRONG = 0.60
MAX_FEATURES = 60
MAX_CATEGORIES = 50


def cramers_v(a: pd.Series, b: pd.Series) -> float | None:
    """Bias-corrected Cramer's V between two categorical series (None if undefined)."""
    d = pd.DataFrame({"a": a.astype(str).to_numpy(), "b": b.astype(str).to_numpy()})
    tab = pd.crosstab(d["a"], d["b"]).to_numpy(dtype=float)
    n = tab.sum()
    r, k = tab.shape
    if n < 2 or r < 2 or k < 2:
        return None
    expected = np.outer(tab.sum(1), tab.sum(0)) / n
    chi2 = float(((tab - expected) ** 2 / expected).sum())
    phi2 = max(0.0, chi2 / n - (k - 1) * (r - 1) / (n - 1))
    kc = k - (k - 1) ** 2 / (n - 1)
    rc = r - (r - 1) ** 2 / (n - 1)
    denom = min(kc - 1, rc - 1)
    return float(np.sqrt(phi2 / denom)) if denom > 0 else None


def correlation_ratio(groups: pd.Series, values: pd.Series) -> float | None:
    """Eta: how much of the variation of ``values`` the groups explain (0 to 1)."""
    v = pd.to_numeric(values, errors="coerce")
    ok = v.notna().to_numpy()
    g = groups.astype(str).to_numpy()[ok]
    x = v.to_numpy(dtype=float)[ok]
    if len(x) < 2 or len(set(g)) < 2:
        return None
    total = float(((x - x.mean()) ** 2).sum())
    if total <= 0:
        return None
    between = 0.0
    for lab in set(g):
        xs = x[g == lab]
        between += len(xs) * (xs.mean() - x.mean()) ** 2
    return float(np.sqrt(min(1.0, between / total)))


def scan(
    X: pd.DataFrame,
    groups: pd.Series,
    exclude: set[str],
    importance: dict[str, float] | None = None,
) -> list[dict[str, Any]]:
    """Features of ``X`` associated with ``groups`` at least moderately, strongest first."""
    out: list[dict[str, Any]] = []
    cols = [c for c in X.columns if str(c) not in exclude][:MAX_FEATURES]
    for c in cols:
        s = X[c]
        numeric = pd.api.types.is_numeric_dtype(s) and not pd.api.types.is_bool_dtype(s)
        n_unique = s.nunique(dropna=True)
        if n_unique < 2:
            continue
        if not numeric and n_unique > min(MAX_CATEGORIES, max(2, len(s) // 2)):
            continue  # identifier-like text inflates the association
        try:
            if numeric:
                strength, kind = correlation_ratio(groups, s), "eta"
            else:
                strength, kind = cramers_v(s.fillna("(missing)"), groups), "cramers_v"
        except Exception:  # noqa: BLE001
            continue
        if strength is None or strength < PROXY_MODERATE:
            continue
        out.append(
            {
                "column": str(c),
                "strength": float(strength),
                "measure": kind,
                "level": "strong" if strength >= PROXY_STRONG else "moderate",
                "importance": (importance or {}).get(str(c)),
            }
        )
    out.sort(key=lambda r: -r["strength"])
    return out[:10]
