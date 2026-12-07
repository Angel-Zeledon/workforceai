"""Per-customer tables as of a cut-off date, with labels from the days after it.

Features only see orders up to and including ``cutoff``; labels only see the days after
it, so a model trained on the table never learns from the future.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

#: Channels kept as they are; every other one becomes "other" (bounds one-hot columns).
MAX_CHANNELS = 20

FEATURES = (
    "recency_days",
    "orders",
    "total_spent",
    "avg_order_value",
    "tenure_days",
    "avg_gap_days",
    "lapse_ratio",
    "orders_last_30d",
    "orders_last_90d",
    "spent_last_90d",
    "active_months",
    "distinct_products",
    "main_channel",
)


def customer_table(orders: pd.DataFrame, cutoff: pd.Timestamp) -> pd.DataFrame:
    """Features per customer who ordered on or before ``cutoff`` (index: customer)."""
    o = orders[orders["date"] <= cutoff]
    g = o.groupby("customer", sort=False)
    t = g.agg(
        first=("date", "min"),
        last=("date", "max"),
        orders=("date", "size"),
        total_spent=("amount", "sum"),
    )
    t["recency_days"] = (cutoff - t["last"]).dt.days
    t["tenure_days"] = (cutoff - t["first"]).dt.days
    t["avg_order_value"] = (t["total_spent"] / t["orders"]).round(2)
    span = (t["last"] - t["first"]).dt.days
    t["avg_gap_days"] = np.where(t["orders"] > 1, span / (t["orders"] - 1).clip(lower=1), np.nan)
    gap = t["avg_gap_days"]
    t["lapse_ratio"] = (t["recency_days"] / gap.where(gap > 0)).round(3)
    for days in (30, 90):
        recent = o[o["date"] > cutoff - pd.Timedelta(days=days)]
        rg = recent.groupby("customer")
        t[f"orders_last_{days}d"] = rg.size().reindex(t.index).fillna(0).astype(int)
        if days == 90:
            t["spent_last_90d"] = rg["amount"].sum().reindex(t.index).fillna(0.0).round(2)
    t["active_months"] = (
        o.assign(m=o["date"].dt.to_period("M")).groupby("customer")["m"].nunique().reindex(t.index)
    )
    if "product" in o and o["product"].notna().any():
        t["distinct_products"] = o.groupby("customer")["product"].nunique().reindex(t.index)
    else:
        t["distinct_products"] = 0
    if "channel" in o and o["channel"].notna().any():
        ch = o.dropna(subset=["channel"])[["customer", "channel"]]
        top = ch["channel"].value_counts().head(MAX_CHANNELS).index
        ch = ch.assign(channel=ch["channel"].where(ch["channel"].isin(top), "other"))
        # Most frequent channel per customer (ties: alphabetical), without a Python loop.
        counts = ch.groupby(["customer", "channel"]).size().rename("n").reset_index()
        counts = counts.sort_values(["customer", "n", "channel"], ascending=[True, False, True])
        main = counts.drop_duplicates("customer").set_index("customer")["channel"]
        t["main_channel"] = main.reindex(t.index).fillna("unknown")
    else:
        t["main_channel"] = "unknown"
    t["total_spent"] = t["total_spent"].round(2)
    t["avg_gap_days"] = t["avg_gap_days"].round(1)
    t = t.drop(columns=["first", "last"])
    t.index.name = "customer_id"
    return t[list(FEATURES)]


def labels(orders: pd.DataFrame, cutoff: pd.Timestamp, index: pd.Index, churn_days: int, value_days: int) -> pd.DataFrame:
    """``churned`` (no order within ``churn_days`` after cutoff) and ``value_next`` (spend in ``value_days``)."""
    after = orders[orders["date"] > cutoff]
    near = after[after["date"] <= cutoff + pd.Timedelta(days=churn_days)]
    ordered_soon = near.groupby("customer").size().reindex(index).fillna(0) > 0
    far = after[after["date"] <= cutoff + pd.Timedelta(days=value_days)]
    value = far.groupby("customer")["amount"].sum().reindex(index).fillna(0.0).round(2)
    out = pd.DataFrame(index=index)
    out["churned"] = (~ordered_soon).astype(int)
    out["value_next"] = value
    return out


def plan_windows(history_days: int, churn_days: int, value_days: int) -> tuple[int, int, int]:
    """``(churn_days, value_days, training_days_before_cutoff)``; the value window shrinks when history is short.

    The training cut-off is ``last_date - max(churn, value)``; we need at least 30 days of history before it.
    """
    value = value_days
    while value > 30 and history_days - max(churn_days, value) < 30:
        value = max(30, value // 2)
    window = max(churn_days, value)
    return churn_days, value, history_days - window
