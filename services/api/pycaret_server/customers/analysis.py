"""No-ML customer analytics: key numbers, RFM segments, ABC, cohorts, overdue watch list.

Everything is deterministic and vectorised. Findings are ``{code, severity, params}``
dicts; the wording lives in the web catalogues (en + es).
"""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd

SEGMENTS = (
    "champions",
    "loyal",
    "potential_loyal",
    "new",
    "promising",
    "need_attention",
    "about_to_sleep",
    "at_risk",
    "cant_lose",
    "hibernating",
    "lost",
)

MIN_HISTORY_DAYS = 60
MIN_CUSTOMERS = 50


def finding(code: str, severity: str = "info", **params: Any) -> dict[str, Any]:
    return {"code": code, "severity": severity, "params": params}


def _score(values: pd.Series, *, higher_is_better: bool = True) -> pd.Series:
    """1-5 by percentile rank; equal values share a score."""
    v = values if higher_is_better else -values
    pct = (v.rank(method="min") - 1) / max(len(v), 1)
    return np.minimum(np.floor(pct * 5).astype(int) + 1, 5)


def segment_of(r: int, f: int) -> str:
    if r >= 4 and f >= 4:
        return "champions"
    if r <= 2 and f >= 4:
        return "cant_lose"
    if f >= 4 or (r >= 3 and f == 3):
        return "loyal"
    if r >= 4 and f == 1:
        return "new"
    if r >= 4 and f in (2, 3):
        return "potential_loyal"
    if r == 3 and f in (1, 2):
        return "promising" if f == 2 else "need_attention"
    if r <= 2 and f == 3:
        return "at_risk"
    if r == 2:
        return "about_to_sleep"
    if r == 1 and f == 1:
        return "lost"
    return "hibernating"


def customer_summary(orders: pd.DataFrame) -> pd.DataFrame:
    """One row per customer: recency, frequency, money, first/last order, average gap."""
    as_of = orders["date"].max() + pd.Timedelta(days=1)
    g = orders.groupby("customer", sort=False)
    out = g.agg(
        first_order=("date", "min"),
        last_order=("date", "max"),
        frequency=("date", "size"),
        monetary=("amount", "sum"),
    )
    out["recency_days"] = (as_of - out["last_order"]).dt.days
    span = (out["last_order"] - out["first_order"]).dt.days
    out["avg_gap_days"] = np.where(out["frequency"] > 1, span / (out["frequency"] - 1).clip(lower=1), np.nan)
    return out


def kpis(orders: pd.DataFrame, summary: pd.DataFrame) -> dict[str, Any]:
    revenue = float(orders["amount"].sum())
    n = len(summary)
    ranked = summary["monetary"].sort_values(ascending=False)
    top = max(1, int(np.ceil(n * 0.1)))
    first, last = orders["date"].min(), orders["date"].max()
    return {
        "customers": n,
        "orders": int(len(orders)),
        "revenue": round(revenue, 2),
        "avg_order_value": round(revenue / len(orders), 2),
        "orders_per_customer": round(len(orders) / n, 2),
        "repeat_rate": round(float((summary["frequency"] >= 2).mean()), 4),
        "top10_share": round(float(ranked.head(top).sum() / revenue), 4) if revenue else 0.0,
        "first_date": first.date().isoformat(),
        "last_date": last.date().isoformat(),
        "history_days": int((last - first).days),
    }


def rfm(summary: pd.DataFrame) -> tuple[pd.DataFrame, list[dict[str, Any]]]:
    """Scores and segment per customer, plus a summary per segment."""
    s = summary.copy()
    s["r_score"] = _score(s["recency_days"], higher_is_better=False)
    s["f_score"] = _score(s["frequency"])
    s["m_score"] = _score(s["monetary"])
    s["segment"] = [segment_of(int(r), int(f)) for r, f in zip(s["r_score"], s["f_score"], strict=True)]
    total = float(s["monetary"].sum()) or 1.0
    rows: list[dict[str, Any]] = []
    for name in SEGMENTS:
        part = s[s["segment"] == name]
        if part.empty:
            continue
        rows.append(
            {
                "segment": name,
                "customers": int(len(part)),
                "share_customers": round(len(part) / len(s), 4),
                "revenue": round(float(part["monetary"].sum()), 2),
                "share_revenue": round(float(part["monetary"].sum()) / total, 4),
                "avg_recency_days": round(float(part["recency_days"].mean()), 1),
                "avg_orders": round(float(part["frequency"].mean()), 2),
                "avg_spend": round(float(part["monetary"].mean()), 2),
            }
        )
    return s, rows


def _abc_classes(values: pd.Series) -> pd.Series:
    ordered = values.sort_values(ascending=False, kind="stable")
    total = float(ordered.sum()) or 1.0
    before = ordered.cumsum() - ordered  # share already covered before this one
    share_before = before / total
    cls = np.where(share_before < 0.80, "A", np.where(share_before < 0.95, "B", "C"))
    return pd.Series(cls, index=ordered.index)


def _abc_table(values: pd.Series, top: int) -> dict[str, Any]:
    cls = _abc_classes(values)
    total = float(values.sum()) or 1.0
    classes = []
    for c in ("A", "B", "C"):
        idx = cls.index[cls == c]
        classes.append(
            {
                "class": c,
                "items": int(len(idx)),
                "share_items": round(len(idx) / len(values), 4),
                "revenue": round(float(values.loc[idx].sum()), 2),
                "share_revenue": round(float(values.loc[idx].sum()) / total, 4),
            }
        )
    top_rows = [
        {"id": str(i), "revenue": round(float(values.loc[i]), 2), "class": str(cls.loc[i])}
        for i in cls.index[:top]
    ]
    return {"classes": classes, "top": top_rows}


def abc(orders: pd.DataFrame, summary: pd.DataFrame, top: int = 20) -> dict[str, Any]:
    out: dict[str, Any] = {"customers": _abc_table(summary["monetary"], top), "products": None}
    prod = orders["product"].dropna() if "product" in orders else pd.Series(dtype=object)
    if len(prod) and orders["product"].notna().mean() >= 0.5:
        by = orders.dropna(subset=["product"]).groupby("product")["amount"].sum()
        if len(by) >= 2:
            out["products"] = _abc_table(by, top)
    return out


def cohorts(orders: pd.DataFrame, max_cohorts: int = 12, max_offset: int = 11) -> dict[str, Any]:
    """Monthly cohorts by first order: share of the cohort ordering again k months later."""
    o = orders[["customer", "date", "amount"]].copy()
    o["month"] = o["date"].dt.to_period("M")
    first = o.groupby("customer")["month"].min().rename("cohort")
    o = o.join(first, on="customer")
    o["offset"] = (o["month"] - o["cohort"]).apply(lambda x: x.n)
    last_month = o["month"].max()
    sizes = first.value_counts().sort_index()
    cohort_list = list(sizes.index)[-max_cohorts:]
    active = o.groupby(["cohort", "offset"])["customer"].nunique()
    spend = o.groupby(["cohort", "offset"])["amount"].sum()
    rows = []
    for c in cohort_list:
        n = int(sizes.loc[c])
        possible = int((last_month - c).n)
        cells: list[float | None] = []
        for k in range(max_offset + 1):
            if k > possible:
                cells.append(None)
            else:
                cells.append(round(float(active.get((c, k), 0)) / n, 4))
        rows.append(
            {
                "cohort": str(c),
                "customers": n,
                "retention": cells,
                "revenue_per_customer": round(float(spend.loc[c].sum()) / n, 2),
            }
        )
    return {"months": list(range(max_offset + 1)), "rows": rows}


def watch_list(s: pd.DataFrame, limit: int = 200) -> pd.DataFrame:
    """Repeat customers who are past twice their own usual gap (and not long gone)."""
    gap = s["avg_gap_days"]
    ratio = s["recency_days"] / gap.where(gap > 0)
    mask = (s["frequency"] >= 2) & (ratio > 2) & (s["recency_days"] <= 365)
    w = s[mask].copy()
    w["lapse_ratio"] = ratio[mask].round(2)
    return w.sort_values("monetary", ascending=False).head(limit)


def history_findings(orders: pd.DataFrame, summary: pd.DataFrame, stats: dict[str, int]) -> list[dict[str, Any]]:
    k = kpis(orders, summary)
    out: list[dict[str, Any]] = []
    if k["history_days"] < MIN_HISTORY_DAYS:
        out.append(finding("short_history_blocker", "blocker", days=k["history_days"], min=MIN_HISTORY_DAYS))
    elif k["history_days"] < 180:
        out.append(finding("short_history", "warning", days=k["history_days"]))
    if k["customers"] < MIN_CUSTOMERS:
        out.append(finding("few_customers_blocker", "blocker", customers=k["customers"], min=MIN_CUSTOMERS))
    elif k["customers"] < 300:
        out.append(finding("few_customers", "warning", customers=k["customers"]))
    if k["repeat_rate"] < 0.05:
        out.append(finding("few_repeat", "warning", share=round(k["repeat_rate"] * 100, 1)))
    elif k["repeat_rate"] < 0.2:
        out.append(finding("mostly_one_time", "info", share=round((1 - k["repeat_rate"]) * 100, 1)))
    dropped = stats.get("dropped_customer", 0) + stats.get("dropped_date", 0) + stats.get("dropped_amount", 0)
    if dropped:
        out.append(
            finding(
                "dropped_rows",
                "warning" if dropped > 0.05 * max(stats.get("rows", 1), 1) else "info",
                rows=dropped,
                customer=stats.get("dropped_customer", 0),
                date=stats.get("dropped_date", 0),
                amount=stats.get("dropped_amount", 0),
            )
        )
    if stats.get("refunds"):
        out.append(finding("refunds_ignored", "info", rows=stats["refunds"]))
    if stats.get("merged_lines"):
        out.append(finding("lines_merged", "info", lines=stats["merged_lines"]))
    if k["top10_share"] >= 0.5:
        out.append(finding("concentrated", "info", share=round(k["top10_share"] * 100)))
    return out
