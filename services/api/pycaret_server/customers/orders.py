"""Turn a raw orders table into a clean ``customer, date, amount[, product, channel]`` frame."""

from __future__ import annotations

from typing import Any

import pandas as pd


class OrdersError(Exception):
    """A coded problem with the orders (``code`` is an API error code)."""

    def __init__(self, code: str, message: str, **params: Any) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.params = params


def parse_amounts(s: pd.Series) -> pd.Series:
    """Numbers from numbers or text such as ``1,234.56``, ``1.234,56`` or ``EUR 12,50``."""
    if pd.api.types.is_numeric_dtype(s):
        return pd.to_numeric(s, errors="coerce")
    t = s.astype("string").str.strip()
    t = t.str.replace(r"[^\d,.\-]", "", regex=True)
    has_dot = t.str.contains(r"\.", regex=True, na=False)
    has_comma = t.str.contains(",", regex=False, na=False)
    both = has_dot & has_comma
    last_comma_after_dot = both & (t.str.rfind(",") > t.str.rfind("."))
    comma_decimal = last_comma_after_dot | (
        has_comma & ~has_dot & t.str.contains(r",\d{1,2}$", regex=True, na=False)
    )
    out = t.copy()
    eu = comma_decimal.fillna(False)
    out[eu] = t[eu].str.replace(".", "", regex=False).str.replace(",", ".", regex=False)
    other = ~eu
    out[other] = t[other].str.replace(",", "", regex=False)
    return pd.to_numeric(out, errors="coerce")


def parse_dates(s: pd.Series) -> pd.Series:
    """Dates (timezone dropped, day precision kept as datetime64)."""
    if pd.api.types.is_datetime64_any_dtype(s):
        d = pd.to_datetime(s, errors="coerce")
    else:
        d = pd.to_datetime(s, errors="coerce", format="mixed")
    if getattr(d.dt, "tz", None) is not None:
        d = d.dt.tz_convert("UTC").dt.tz_localize(None)
    return d


def clean_orders(
    df: pd.DataFrame,
    mapping: dict[str, str | None],
    *,
    max_rows: int,
    max_customers: int,
) -> tuple[pd.DataFrame, dict[str, int]]:
    """Return ``(orders, stats)``; one row per order (line items are merged when an order id is mapped)."""
    if len(df) > max_rows:
        raise OrdersError(
            "customers_too_many_rows",
            f"too many rows ({len(df)}); the limit is {max_rows}",
            rows=len(df),
            limit=max_rows,
        )
    raw = len(df)
    frame = pd.DataFrame(
        {
            "customer": df[mapping["customer"]].astype("string").str.strip(),
            "date": parse_dates(df[mapping["date"]]),
            "amount": parse_amounts(df[mapping["amount"]]),
        }
    )
    for role in ("order_id", "product", "channel"):
        col = mapping.get(role)
        frame[role] = df[col].astype("string").str.strip() if col else pd.NA
    bad_customer = frame["customer"].isna() | (frame["customer"] == "")
    bad_date = frame["date"].isna()
    bad_amount = frame["amount"].isna()
    keep = ~(bad_customer | bad_date | bad_amount)
    stats = {
        "rows": raw,
        "dropped_customer": int(bad_customer.sum()),
        "dropped_date": int((bad_date & ~bad_customer).sum()),
        "dropped_amount": int((bad_amount & ~bad_customer & ~bad_date).sum()),
    }
    frame = frame[keep]
    refunds = frame["amount"] <= 0
    stats["refunds"] = int(refunds.sum())
    frame = frame[~refunds]
    if frame.empty:
        raise OrdersError(
            "customers_no_valid_orders",
            "no order has a customer, a valid date and a positive amount",
        )
    if mapping.get("order_id"):
        has_id = frame["order_id"].notna() & (frame["order_id"] != "")
        keyed = frame[has_id]
        lines = len(keyed)
        agg = (
            keyed.groupby(["customer", "order_id"], sort=False)
            .agg(
                date=("date", "min"),
                amount=("amount", "sum"),
                product=("product", "first"),
                channel=("channel", "first"),
            )
            .reset_index()
        )
        stats["merged_lines"] = lines - len(agg)
        frame = pd.concat([agg, frame[~has_id]], ignore_index=True)
    else:
        stats["merged_lines"] = 0
    frame["date"] = frame["date"].dt.normalize()
    frame = frame.sort_values(["customer", "date"], kind="stable").reset_index(drop=True)
    n_customers = int(frame["customer"].nunique())
    if n_customers > max_customers:
        raise OrdersError(
            "customers_too_many_customers",
            f"too many customers ({n_customers}); the limit is {max_customers}",
            customers=n_customers,
            limit=max_customers,
        )
    stats["orders"] = len(frame)
    stats["customers"] = n_customers
    return frame, stats
