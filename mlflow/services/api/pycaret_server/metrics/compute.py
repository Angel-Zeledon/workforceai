"""Evaluate an approved metric definition on a frame: a number, or one number per group."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import numpy as np
import pandas as pd

from pycaret_server.metrics import expr


@dataclass
class Resolved:
    """An approved metric version as the computation sees it."""

    id: str
    slug: str
    name: str
    version: int
    spec: dict[str, Any]
    approved_by: str | None = None
    approved_at: str | None = None
    components: dict[str, Resolved] = field(default_factory=dict)

    def info(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "id": self.id,
            "slug": self.slug,
            "name": self.name,
            "version": self.version,
            "approved_by": self.approved_by,
            "approved_at": self.approved_at,
            "unit": self.spec.get("unit"),
            "currency": self.spec.get("currency"),
        }
        if self.components:
            out["components"] = [
                {"slug": c.slug, "name": c.name, "version": c.version} for c in self.components.values()
            ]
        return out


def columns_used(m: Resolved) -> list[str]:
    s = m.spec
    cols: list[str] = []
    if s.get("expression"):
        cols += expr.columns_of(expr.parse(s["expression"]))
    if s.get("column"):
        cols.append(s["column"])
    cols += [f["column"] for f in s.get("filters", [])]
    for c in m.components.values():
        cols += columns_used(c)
    return list(dict.fromkeys(cols))


def _mask(df: pd.DataFrame, spec: dict[str, Any], kinds: dict[str, str]) -> pd.Series:
    from pycaret_server.ask_data.executor import _filter_mask

    mask = pd.Series(True, index=df.index)
    for f in spec.get("filters", []):
        mask &= _filter_mask(df, f, kinds)
    return mask


def _leaf(df: pd.DataFrame, m: Resolved, kinds: dict[str, str], keys: list[pd.Series] | None) -> Any:
    s = m.spec
    agg = s["aggregation"]
    mask = _mask(df, s, kinds)
    if agg == "count":
        v = mask.astype(float)
        return v.groupby(keys, observed=True).sum() if keys else float(v.sum())
    if agg == "count_distinct":
        v = df[s["column"]].where(mask)
        return v.groupby(keys, observed=True).nunique() if keys else float(v.nunique())
    v = expr.evaluate(expr.parse(s["expression"]), df).where(mask)
    if agg == "sum":
        return v.groupby(keys, observed=True).sum() if keys else float(v.sum())
    return v.groupby(keys, observed=True).mean() if keys else (float(v.mean()) if v.notna().any() else np.nan)


def evaluate(
    df: pd.DataFrame, m: Resolved, kinds: dict[str, str], keys: list[pd.Series] | None = None
) -> Any:
    """A float (``keys`` None) or a Series indexed by the group keys. Ratio: 0 denominator is missing."""
    if m.spec["aggregation"] != "ratio":
        return _leaf(df, m, kinds, keys)
    num = _leaf(df, m.components[m.spec["numerator"]], kinds, keys)
    den = _leaf(df, m.components[m.spec["denominator"]], kinds, keys)
    if keys:
        return num / den.where(den != 0)
    return float(num / den) if den else float("nan")


# ------------------------------------------------------------------ drivers


def drivers_columns(df: pd.DataFrame, m: Resolved, kinds: dict[str, str]) -> dict[str, Any] | None:
    """Hidden columns for the key-driver engine, or ``None`` when it cannot take this metric.

    Returns ``{"agg": "sum"|"ratio", "num": Series, "den": Series | None}``: the row
    values are zero where the metric's filters leave the row out, so no rows are dropped.
    """

    def additive(leaf: Resolved) -> tuple[pd.Series, bool] | None:
        s = leaf.spec
        mask = _mask(df, s, kinds)
        if s["aggregation"] == "count":
            return mask.astype(float), True
        if s["aggregation"] == "sum":
            v = expr.evaluate(expr.parse(s["expression"]), df)
            return v.where(mask, 0.0).fillna(0.0), True
        if s["aggregation"] == "count_distinct":
            # Adds up across segments only when every value of the column appears once (an
            # order id in a table with one row per order); otherwise a segment split would
            # count the same value twice.
            col = s.get("column")
            if not col or col not in df.columns:
                return None
            vals = df[col]
            if vals.notna().sum() != vals.nunique(dropna=True):
                return None
            return (mask & vals.notna()).astype(float), True
        if s["aggregation"] == "avg":
            v = expr.evaluate(expr.parse(s["expression"]), df)
            return v.where(mask & v.notna(), 0.0), False
        return None

    spec = m.spec
    if spec["aggregation"] == "ratio":
        a = additive(m.components[spec["numerator"]])
        b = additive(m.components[spec["denominator"]])
        if a is None or b is None or not (a[1] and b[1]):
            return None
        return {"agg": "ratio", "num": a[0], "den": b[0]}
    if spec["aggregation"] == "avg":
        v, _ = additive(m) or (None, False)
        mask = _mask(df, spec, kinds)
        val = expr.evaluate(expr.parse(spec["expression"]), df)
        return {"agg": "ratio", "num": v, "den": (mask & val.notna()).astype(float)}
    one = additive(m)
    if one is None:
        return None
    return {"agg": "sum", "num": one[0], "den": None}


def drivers_compatible(m: Resolved) -> bool:
    ok = {"sum", "count", "avg"}
    if m.spec["aggregation"] in ok:
        return True
    if m.spec["aggregation"] == "ratio":
        return all(
            c.spec["aggregation"] in {"sum", "count", "count_distinct"} for c in m.components.values()
        )
    return False
