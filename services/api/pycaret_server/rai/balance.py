"""Data balance of the training rows: how the target and the groups of each category are spread.

For classification: the share of each class, and per categorical input the share of rows of
each level and the rate of the positive class inside it. For regression: the target's spread
and, per level, the mean target. A column whose name looks like a protected attribute (sex,
age, nationality...) is flagged when its smallest group holds under ``SMALL_GROUP`` of the
rows or its rates differ by more than ``RATE_GAP`` (classification) - a hint to run the
fairness check, not a verdict.
"""

from __future__ import annotations

import math
from typing import Any

from pycaret_server.whatif.columns import is_protected_name

MAX_COLUMNS = 20
MAX_LEVELS = 8
SMALL_GROUP = 0.05
RATE_GAP = 0.2
MAX_LEVELS_CATEGORICAL = 50


def _positive(md: Any) -> str | None:
    classes = md.ctx.classes or []
    return classes[-1] if classes else None


def balance(md: Any) -> dict[str, Any]:
    """Target balance and per-column group balance of the training sample."""
    import pandas as pd

    X = md.X_train if md.X_train is not None and len(md.X_train) else md.X
    y = md.y_train if md.y_train is not None and len(md.X_train) else md.y
    y = pd.Series(list(y))
    n = len(X)
    out: dict[str, Any] = {"rows": int(n), "task": md.task, "columns": []}
    clf = md.task == "classification"
    positive = _positive(md) if clf else None
    if clf:
        counts = y.astype(str).value_counts()
        out["target"] = {
            "kind": "classes",
            "positive_class": positive,
            "classes": [
                {"value": str(k), "n": int(v), "share": round(int(v) / max(1, len(y)), 6)}
                for k, v in sorted(counts.items(), key=lambda kv: (-kv[1], str(kv[0])))
            ],
        }
        shares = [c["share"] for c in out["target"]["classes"]]
        out["target"]["imbalance_ratio"] = (
            round(max(shares) / min(shares), 4) if shares and min(shares) > 0 else None
        )
    else:
        v = pd.to_numeric(y, errors="coerce").dropna()
        out["target"] = {
            "kind": "number",
            "mean": float(v.mean()) if len(v) else None,
            "p05": float(v.quantile(0.05)) if len(v) else None,
            "median": float(v.median()) if len(v) else None,
            "p95": float(v.quantile(0.95)) if len(v) else None,
        }
    y_pos = (
        (y.astype(str) == str(positive)).astype(float) if clf else pd.to_numeric(y, errors="coerce")
    )
    cats = [
        f
        for f in md.features
        if md.ctx.profiles.get(f, {}).get("kind") == "choice"
        and md.ctx.profiles.get(f, {}).get("blocked") != "id"
    ]
    # Protected-looking numbers (age...) are shown in quartile bands.
    banded = [
        f
        for f in md.features
        if md.ctx.profiles.get(f, {}).get("kind") == "number" and is_protected_name(f)
    ]
    cats = sorted(cats + banded, key=lambda f: (not is_protected_name(f), f))
    for f in cats[:MAX_COLUMNS]:
        if f in banded:
            num = pd.to_numeric(X[f], errors="coerce")
            try:
                bands = pd.qcut(num, 4, duplicates="drop")
            except ValueError:
                continue
            s = bands.astype(object).where(bands.notna(), "(missing)").astype(str)
        else:
            s = X[f].astype(object).where(X[f].notna(), "(missing)").astype(str)
        if s.nunique() > MAX_LEVELS_CATEGORICAL:
            continue
        groups = []
        for level, idx in sorted(
            s.groupby(s).groups.items(), key=lambda kv: (-len(kv[1]), str(kv[0]))
        ):
            vals = y_pos.loc[idx]
            rate = float(vals.mean()) if len(vals) and not math.isnan(float(vals.mean())) else None
            groups.append(
                {
                    "value": str(level),
                    "n": int(len(idx)),
                    "share": round(len(idx) / max(1, n), 6),
                    "rate": rate,
                }
            )
        shown = groups[:MAX_LEVELS]
        if len(groups) > MAX_LEVELS:
            rest = groups[MAX_LEVELS:]
            m = sum(g["n"] for g in rest)
            rates = [g["rate"] * g["n"] for g in rest if g["rate"] is not None]
            shown.append(
                {
                    "value": "(other)",
                    "n": m,
                    "share": round(m / max(1, n), 6),
                    "rate": (sum(rates) / m) if m and rates else None,
                }
            )
        rates = [g["rate"] for g in groups if g["rate"] is not None and g["n"] >= 30]
        gap = (max(rates) - min(rates)) if len(rates) >= 2 else None
        smallest = min(g["share"] for g in groups) if groups else None
        protected = is_protected_name(f)
        flag = bool(
            protected
            and (
                (smallest is not None and smallest < SMALL_GROUP)
                or (clf and gap is not None and gap > RATE_GAP)
            )
        )
        out["columns"].append(
            {
                "column": f,
                "protected_like": protected,
                "groups": shown,
                "smallest_share": smallest,
                "rate_gap": None if gap is None else round(float(gap), 6),
                "flag": flag,
            }
        )
    out["flags"] = [c["column"] for c in out["columns"] if c["flag"]]
    out["rate_kind"] = "positive_rate" if clf else "mean_target"
    return out
