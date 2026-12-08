"""Turn a raw orders table into a clean ``customer, date, amount[, product, channel]`` frame."""

from __future__ import annotations

from typing import Any

import numpy as np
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


#: Order states that are not a sale (Shopify financial status, WooCommerce status, Spanish).
EXCLUDED_STATUS = frozenset(
    {
        "cancelled",
        "canceled",
        "cancelado",
        "cancelada",
        "anulado",
        "anulada",
        "void",
        "voided",
        "failed",
        "fallido",
        "fallida",
        "pending",
        "pendiente",
        "refunded",
        "reembolsado",
        "reembolsada",
        "devuelto",
        "devuelta",
        "test",
        "prueba",
        "draft",
        "borrador",
        "checkout_draft",
        "trash",
        "papelera",
        "expired",
        "caducado",
    }
)
#: Customer ids that mean "no account" (WooCommerce sends 0 for every guest checkout).
GUEST_IDS = frozenset(
    {
        "",
        "0",
        "0.0",
        "-",
        "guest",
        "invitado",
        "invitada",
        "none",
        "null",
        "nan",
        "n/a",
        "na",
        "anonymous",
        "anonimo",
        "anónimo",
        "sin cliente",
    }
)
_TRUE = frozenset({"true", "1", "yes", "y", "t", "si", "sí", "x"})


def _text(s: pd.Series) -> pd.Series:
    return s.astype("string").str.strip()


def normalise_email(s: pd.Series) -> pd.Series:
    """Lower-case, trimmed e-mails; anything without an ``@`` is not an e-mail."""
    t = _text(s).str.lower()
    return t.where(t.str.contains("@", regex=False, na=False))


def identity(customer: pd.Series, email: pd.Series | None) -> pd.Series:
    """Who placed each row: the customer id, else the normalised e-mail, else ``<NA>`` (unidentified).

    Ids that mean "guest" (``0``, empty, ``guest`` ...) are not an identity: all WooCommerce
    guests share id 0 and must not become one customer with hundreds of orders. An id that is
    an e-mail is normalised the same way, so ``Ana@x.com `` and ``ana@x.com`` are one person.
    """
    cid = _text(customer)
    guest = cid.isna() | cid.str.lower().isin(GUEST_IDS)
    is_mail = cid.str.contains("@", regex=False, na=False)
    cid = cid.where(~is_mail, cid.str.lower())
    out = cid.where(~guest)
    if email is not None:
        out = out.fillna(normalise_email(email))
    return out


def excluded_by_status(status: pd.Series, column: str) -> pd.Series:
    """True for rows whose status says the order is not a sale.

    A "cancelled at" style column (a date when the order was cancelled) excludes any row
    with a value; a status column excludes the states in :data:`EXCLUDED_STATUS`.
    """
    t = _text(status)
    name = column.lower()
    if name.strip().replace(" ", "_") in ("counts_as_sale", "is_sale"):
        # A yes/no "is this a sale" flag (the store connectors' ``counts_as_sale``).
        return t.str.lower().isin({"false", "0", "no", "f", "n"}).fillna(False).astype(bool)
    if "cancel" in name or "anulad" in name:
        return t.notna() & (t != "") & ~t.str.lower().isin({"false", "0", "no"})
    norm = t.str.lower().str.replace(r"[\s\-]+", "_", regex=True)
    return norm.isin(EXCLUDED_STATUS).fillna(False).astype(bool)


def clean_orders(
    df: pd.DataFrame,
    mapping: dict[str, str | None],
    *,
    max_rows: int,
    max_customers: int,
    prices_include_tax: bool = False,
    vat_rate: float | None = None,
) -> tuple[pd.DataFrame, dict[str, Any]]:
    """Return ``(orders, stats)``: one row per **sale**, amounts net, customers identified.

    - Cancelled, voided, failed, pending, refunded-in-full and test orders are left out
      (``status`` / ``test`` columns).
    - With an order number, every line of an order becomes one row: order-level columns
      left blank on the extra lines (Shopify's CSV) are taken from the order's first line,
      and negative lines (returns) are **subtracted from their order**. An order whose net
      amount ends at zero or below is a full refund and is left out.
    - A ``refund`` column is subtracted; a gross total (tax and shipping included) has the
      ``tax`` and ``shipping`` columns subtracted when they are mapped.
    - Guest checkouts are not merged into one customer: a guest id falls back to the
      normalised e-mail; with neither, the order is counted (``guest_orders``) and left out
      of per-customer numbers.
    - ``prices_include_tax`` (an uploaded file from a shop whose prices include VAT): the
      ``tax`` column is subtracted when mapped, otherwise the amount is divided by
      ``1 + vat_rate / 100``. Off by default; store connections already give net sales.
    - A ``cost`` column gives ``margin`` per order; mixed currencies are refused.
    """
    from pycaret_server.customers.mapping import amount_basis

    if len(df) > max_rows:
        raise OrdersError(
            "customers_too_many_rows",
            f"too many rows ({len(df)}); the limit is {max_rows}",
            rows=len(df),
            limit=max_rows,
        )
    raw = len(df)
    col = {role: (mapping.get(role) or None) for role in mapping}
    if prices_include_tax and not col.get("tax") and not vat_rate:
        raise OrdersError(
            "customers_vat_rate_needed",
            "prices include tax: give the VAT rate or choose the column with the tax of each order",
        )
    frame = pd.DataFrame(
        {
            "customer": identity(
                df[col["customer"]], df[col["email"]] if col.get("email") else None
            ),
            "date": parse_dates(df[col["date"]]),
            "amount": parse_amounts(df[col["amount"]]),
        }
    )
    for role in ("order_id", "product", "channel", "currency"):
        frame[role] = _text(df[col[role]]) if col.get(role) else pd.NA
    for role in ("refund", "tax", "shipping", "cost"):
        frame[role] = parse_amounts(df[col[role]]) if col.get(role) else np.nan
    excluded = pd.Series(False, index=df.index)
    if col.get("status"):
        excluded = excluded | excluded_by_status(df[col["status"]], col["status"])
    test = pd.Series(False, index=df.index)
    if col.get("test"):
        test = _text(df[col["test"]]).str.lower().isin(_TRUE).fillna(False).astype(bool)
    frame["excluded"] = excluded.to_numpy()
    frame["test"] = test.to_numpy()

    keyed = bool(col.get("order_id"))
    if keyed:
        has_id = frame["order_id"].notna() & (frame["order_id"] != "")
        oid = frame["order_id"].where(has_id)
        # Order-level values blank on extra lines come from the order's other lines.
        for c in ("customer", "date", "currency"):
            frame[c] = frame[c].fillna(frame.groupby(oid)[c].transform("first"))
        for c in ("excluded", "test"):
            frame[c] = frame[c] | frame.groupby(oid)[c].transform("max").fillna(False).astype(bool)
        # An extra line without an amount is part of an order that has one (keep its product).
        order_has_amount = frame["amount"].notna().groupby(oid).transform("max").fillna(False)
        frame.loc[frame["amount"].isna() & has_id & order_has_amount.astype(bool), "amount"] = 0.0
    else:
        has_id = pd.Series(False, index=frame.index)

    bad_date = frame["date"].isna()
    bad_amount = frame["amount"].isna() & ~bad_date
    stats: dict[str, Any] = {
        "rows": raw,
        "dropped_customer": 0,
        "dropped_date": int(bad_date.sum()),
        "dropped_amount": int(bad_amount.sum()),
    }
    frame = frame[~(bad_date | bad_amount)]
    has_id = has_id.loc[frame.index]

    basis = amount_basis(col["amount"])
    stats["amount_basis"] = basis
    # Tax goes when the total is gross, or when the shop says its prices include it.
    take_tax = bool(col.get("tax")) and (basis == "gross" or prices_include_tax)
    take_ship = bool(col.get("shipping")) and basis == "gross"
    if take_tax:
        frame["amount"] = frame["amount"] - frame["tax"].fillna(0.0)
    if take_ship:
        frame["amount"] = frame["amount"] - frame["shipping"].fillna(0.0)
    if basis == "gross" and (take_tax or take_ship):
        stats["amount_basis"] = "net_computed"
    frame["amount"] = frame["amount"] - frame["refund"].fillna(0.0)
    if prices_include_tax:
        if col.get("tax"):
            stats["tax_removed"] = {"column": col["tax"]}
        else:
            # Refunds of a tax-inclusive shop include tax too: divide after netting them.
            frame["amount"] = frame["amount"] / (1.0 + float(vat_rate) / 100.0)
            stats["tax_removed"] = {"rate": float(vat_rate)}
        stats["amount_basis"] = "net_computed"

    # Not a sale: cancelled / voided / pending / test orders (counted once per order).
    out_mask = frame["excluded"] | frame["test"]
    unit = frame["order_id"].where(
        has_id, other=pd.Series(frame.index.astype(str), index=frame.index)
    )
    stats["excluded_orders"] = int(unit[frame["excluded"] & ~frame["test"]].nunique())
    stats["test_orders"] = int(unit[frame["test"]].nunique())
    frame = frame[~out_mask]
    has_id = has_id.loc[frame.index]

    frame["sale"] = frame["amount"] > 0
    if keyed:
        keyed_rows = frame[has_id]
        order_sale = (
            keyed_rows["sale"].groupby(keyed_rows["order_id"]).transform("max").astype(bool)
        )
        # Negative lines (returns) of an order with a sale are netted against that order.
        netted = int(((keyed_rows["amount"] < 0) & order_sale).sum())
        agg = (
            keyed_rows.groupby(["order_id", "customer"], sort=False, dropna=False)
            .agg(
                date=("date", "min"),
                amount=("amount", "sum"),
                cost=("cost", "sum"),
                product=("product", "first"),
                channel=("channel", "first"),
                currency=("currency", "first"),
                sale=("sale", "max"),
            )
            .reset_index()
        )
        stats["merged_lines"] = int(len(keyed_rows) - len(agg))
        stats["refunds_netted"] = netted
        frame = pd.concat([agg, frame[~has_id]], ignore_index=True)
    else:
        stats["merged_lines"] = 0
        stats["refunds_netted"] = 0
    # What is left at zero or below is a full refund (with an order number) or a return /
    # gift row that cannot be matched to its order (without one): not a sale either way.
    nonpositive = frame["amount"] <= 0
    sale = frame["sale"].astype(bool)
    stats["refunded_orders"] = int((nonpositive & sale).sum())
    stats["refunds"] = int((nonpositive & ~sale).sum())
    frame = frame[~nonpositive]

    currencies = sorted({str(c) for c in frame["currency"].dropna().unique() if str(c).strip()})
    if len(currencies) > 1:
        raise OrdersError(
            "customers_mixed_currencies",
            f"the orders are in several currencies ({', '.join(currencies[:5])}); analyse one currency at a time",
            currencies=", ".join(currencies[:5]),
        )
    stats["currency"] = currencies[0] if currencies else None

    guests = frame["customer"].isna()
    stats["guest_orders"] = int(guests.sum())
    stats["guest_revenue"] = round(float(frame.loc[guests, "amount"].sum()), 2)
    frame = frame[~guests]
    if frame.empty:
        raise OrdersError(
            "customers_no_valid_orders",
            "no order has a customer, a valid date and a positive amount",
        )
    frame["margin"] = (frame["amount"] - frame["cost"]) if col.get("cost") else np.nan
    stats["has_cost"] = bool(col.get("cost"))
    frame = frame[["customer", "date", "amount", "margin", "order_id", "product", "channel"]].copy()
    frame["customer"] = frame["customer"].astype("string")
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
