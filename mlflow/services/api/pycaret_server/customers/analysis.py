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
#: Below these the value estimate still trains, but is rough: shown as a warning, never a block.
VALUE_MODEL_DAYS = 180
VALUE_MODEL_REPEAT = 200


def finding(code: str, severity: str = "info", **params: Any) -> dict[str, Any]:
    return {"code": code, "severity": severity, "params": params}


def _score(values: pd.Series, *, higher_is_better: bool = True) -> pd.Series:
    """1-5 by percentile rank; equal values share a score."""
    v = values if higher_is_better else -values
    pct = (v.rank(method="min") - 1) / max(len(v), 1)
    return np.minimum(np.floor(pct * 5).astype(int) + 1, 5)


#: Fixed frequency bands (orders -> F score) used when most customers ordered once.
FREQUENCY_BANDS = ((1, 1), (2, 2), (3, 3), (4, 5), (6, None))
ONE_TIME_SHARE_FOR_BANDS = 0.5


def frequency_score(frequency: pd.Series) -> tuple[pd.Series, str]:
    """``(F score 1-5, mode)``: fixed bands 1 / 2 / 3 / 4-5 / 6+ when over half bought once.

    Percentiles break when most customers have one order: everybody with 2 orders would sit
    above the 70th percentile and score 4 ("best customers"). Bands keep 2 orders a 2.
    """
    if len(frequency) and float((frequency <= 1).mean()) > ONE_TIME_SHARE_FOR_BANDS:
        f = frequency.clip(lower=1)
        score = np.select([f <= 1, f == 2, f == 3, f <= 5], [1, 2, 3, 4], default=5)
        return pd.Series(score, index=frequency.index).astype(int), "bands"
    return _score(frequency), "percentiles"


def segment_of(r: int, f: int, m: int = 3) -> str:
    """Segment from recency, frequency and money scores (1-5).

    Money only splits the two groups whose advice is about spending: champions need at
    least an average spend (else they are loyal), "can't lose" are past *big* spenders
    (else they are at risk).
    """
    if r >= 4 and f >= 4:
        return "champions" if m >= 3 else "loyal"
    if r <= 2 and f >= 4:
        return "cant_lose" if m >= 4 else "at_risk"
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


def value_outlook(
    orders: pd.DataFrame, summary: pd.DataFrame, value_days: int
) -> dict[str, Any] | None:
    """What each segment actually spent in the ``value_days`` after a past cut-off.

    The cut-off is ``value_days`` before the last order, segments are scored on the orders
    up to it, and the spend that followed is averaged per segment and per decile of past
    spend. Money per *group*, not a promise per person; ``None`` when history is too short.
    """
    last = orders["date"].max()
    cutoff = last - pd.Timedelta(days=int(value_days))
    before = orders[orders["date"] <= cutoff]
    if before.empty or (cutoff - orders["date"].min()).days < 30:
        return None
    past = customer_summary(before, as_of=cutoff + pd.Timedelta(days=1))
    past, _rows = rfm(past)
    after = orders[(orders["date"] > cutoff) & (orders["date"] <= last)]
    money = "margin" if "margin" in orders and orders["margin"].notna().any() else "amount"
    spent = after.groupby("customer")[money].sum().reindex(past.index).fillna(0.0)
    bought = after.groupby("customer").size().reindex(past.index).fillna(0) > 0
    seg_rows = []
    for name in SEGMENTS:
        idx = past.index[past["segment"] == name]
        if len(idx) == 0:
            continue
        seg_rows.append(
            {
                "segment": name,
                "customers": int(len(idx)),
                "bought_again": round(float(bought.loc[idx].mean()), 4),
                "avg_next": round(float(spent.loc[idx].mean()), 2),
            }
        )
    ranks = past["monetary"].rank(method="first", ascending=False)
    decile = np.ceil(ranks / len(past) * 10).clip(1, 10).astype(int)
    dec_rows = []
    for d in range(1, 11):
        idx = past.index[decile == d]
        if len(idx) == 0:
            continue
        dec_rows.append(
            {
                "decile": d,
                "customers": int(len(idx)),
                "bought_again": round(float(bought.loc[idx].mean()), 4),
                "avg_next": round(float(spent.loc[idx].mean()), 2),
                "share_next": round(float(spent.loc[idx].sum()) / (float(spent.sum()) or 1.0), 4),
            }
        )
    return {
        "cutoff": cutoff.date().isoformat(),
        "days": int(value_days),
        "basis": "margin" if money == "margin" else "revenue",
        "segments": seg_rows,
        "deciles": dec_rows,
    }


def customer_summary(orders: pd.DataFrame, as_of: pd.Timestamp | None = None) -> pd.DataFrame:
    """One row per customer: recency, frequency, money, first/last order, average gap."""
    if as_of is None:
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


def kpis(orders: pd.DataFrame, summary: pd.DataFrame, stats: dict[str, Any] | None = None) -> dict[str, Any]:
    """Headline numbers. ``revenue`` is net: what ``clean_orders`` kept (see ``revenue_basis``)."""
    stats = stats or {}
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
        "revenue_basis": stats.get("amount_basis", "as_given"),
        "currency": stats.get("currency"),
        "guest_orders": int(stats.get("guest_orders", 0)),
        "guest_revenue": float(stats.get("guest_revenue", 0.0)),
        "excluded_orders": int(stats.get("excluded_orders", 0)) + int(stats.get("test_orders", 0)),
        "has_margin": bool(stats.get("has_cost")),
    }


def rfm(summary: pd.DataFrame) -> tuple[pd.DataFrame, list[dict[str, Any]]]:
    """Scores and segment per customer, plus a summary per segment."""
    s = summary.copy()
    s["r_score"] = _score(s["recency_days"], higher_is_better=False)
    s["f_score"], _mode = frequency_score(s["frequency"])
    s["m_score"] = _score(s["monetary"])
    s["segment"] = [
        segment_of(int(r), int(f), int(m))
        for r, f, m in zip(s["r_score"], s["f_score"], s["m_score"], strict=True)
    ]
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


def rfm_cuts(summary: pd.DataFrame) -> dict[str, Any]:
    """How the scores were cut, for the Segments tab ("frequency bands: 1, 2, 3, 4-5, 6+")."""
    _f, mode = frequency_score(summary["frequency"])
    out: dict[str, Any] = {
        "frequency_mode": mode,
        "one_time_share": round(float((summary["frequency"] <= 1).mean()), 4) if len(summary) else 0.0,
    }
    if mode == "bands":
        out["frequency_bands"] = ["1", "2", "3", "4-5", "6+"]
    return out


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


def value_model_warnings(orders: pd.DataFrame, summary: pd.DataFrame) -> list[dict[str, Any]]:
    """Why the value estimate may be rough (it learns from customers who order again).

    Warnings only: a small shop can still build and try the models.
    """
    if orders.empty:
        return []
    days = int((orders["date"].max() - orders["date"].min()).days)
    repeat = int((summary["frequency"] >= 2).sum())
    if days >= VALUE_MODEL_DAYS and repeat >= VALUE_MODEL_REPEAT:
        return []
    return [
        finding(
            "value_model_small",
            "warning",
            days=days,
            repeat=repeat,
            min_days=VALUE_MODEL_DAYS,
            min_repeat=VALUE_MODEL_REPEAT,
        )
    ]


def history_findings(orders: pd.DataFrame, summary: pd.DataFrame, stats: dict[str, Any]) -> list[dict[str, Any]]:
    k = kpis(orders, summary, stats)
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
    dropped = stats.get("dropped_date", 0) + stats.get("dropped_amount", 0)
    if dropped:
        out.append(
            finding(
                "dropped_rows",
                "warning" if dropped > 0.05 * max(stats.get("rows", 1), 1) else "info",
                rows=dropped,
                date=stats.get("dropped_date", 0),
                amount=stats.get("dropped_amount", 0),
            )
        )
    basis = stats.get("amount_basis")
    removed = stats.get("tax_removed") or {}
    if "column" in removed:
        out.append(finding("amount_tax_removed_column", "info", column=removed["column"]))
    elif "rate" in removed:
        out.append(finding("amount_tax_removed_rate", "info", rate=removed["rate"]))
    if basis == "gross":
        out.append(finding("amount_gross", "warning"))
    elif basis == "net_computed" and not removed:
        out.append(finding("amount_net_computed", "info"))
    if stats.get("excluded_orders") or stats.get("test_orders"):
        out.append(
            finding(
                "orders_excluded",
                "info",
                cancelled=int(stats.get("excluded_orders", 0)),
                test=int(stats.get("test_orders", 0)),
            )
        )
    if stats.get("refunds_netted") or stats.get("refunded_orders"):
        out.append(
            finding(
                "refunds_netted",
                "info",
                lines=int(stats.get("refunds_netted", 0)),
                orders=int(stats.get("refunded_orders", 0)),
            )
        )
    if stats.get("refunds"):
        out.append(finding("refunds_ignored", "info", rows=stats["refunds"]))
    if stats.get("guest_orders"):
        total_orders = stats.get("guest_orders", 0) + stats.get("orders", 0)
        out.append(
            finding(
                "guest_orders",
                "warning" if stats["guest_orders"] > 0.1 * max(total_orders, 1) else "info",
                orders=int(stats["guest_orders"]),
                revenue=round(float(stats.get("guest_revenue", 0.0))),
            )
        )
    if stats.get("merged_lines"):
        out.append(finding("lines_merged", "info", lines=stats["merged_lines"]))
    if k["top10_share"] >= 0.5:
        out.append(finding("concentrated", "info", share=round(k["top10_share"] * 100)))
    return out
