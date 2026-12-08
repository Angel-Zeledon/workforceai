"""Orders with the meaning of a sales report, not of an API answer.

A store's API returns an order as one nested document: line items, refunds, taxes and shipping
inside it, test orders and cancelled ones next to real sales. Summing ``total_price`` per customer
therefore counts tax, shipping, tests, cancellations and refunded money as sales. These helpers
turn the same documents into three flat tables that reconcile with the shop's own sales report:

``orders``
    One row per order, test orders left out. Money columns in the shop currency:
    ``gross_sales`` (product price x quantity, before discounts, without tax),
    ``discounts``, ``returns`` (value of the products refunded, without tax),
    ``net_sales`` = gross_sales - discounts - returns, then ``taxes``, ``shipping``,
    ``refunded_amount`` (money given back) and the store's own totals for reference.
    ``cancelled`` flags cancelled orders and ``counts_as_sale`` says whether the order belongs in a
    sales sum (not cancelled, not a failed or draft checkout). ``customer_key`` is the identity to
    group by: the e-mail in lower case when there is one, else the store's customer id; a guest
    checkout without either has none (never the shared WooCommerce id 0).
``order_lines``
    One row per product line: product, variant, SKU, quantity, unit price, discount, and the
    quantity and value refunded on that line.
``refunds``
    One row per refund: when, how much money, the value of the products and the shipping refunded.

Shopify's report counts a return on the day of the refund; here ``returns`` sits on the order's
own row and each refund keeps its date in ``refunds``. Amounts are rounded to cents.
"""

from __future__ import annotations

from typing import Any

ORDER_TABLES = ("orders", "order_lines", "refunds")

# WooCommerce statuses that are not a sale: unpaid, failed, cancelled, deleted or a draft cart.
_WOO_NOT_SALE = {"pending", "failed", "cancelled", "trash", "checkout-draft", "draft"}


def _money(value: Any) -> float:
    if value is None or value == "":
        return 0.0
    if isinstance(value, dict):  # Shopify "price set": {"shop_money": {"amount": "1.00"}}
        value = (value.get("shop_money") or {}).get("amount")
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def _r(value: float) -> float:
    return round(value + 0.0, 2)


def _email(value: Any) -> str | None:
    text = str(value or "").strip().lower()
    return text or None


def _customer_id(value: Any) -> str | None:
    text = str(value if value is not None else "").strip()
    return None if text in ("", "0", "None", "guest") else text


def _key(email: str | None, customer_id: str | None) -> str | None:
    return email or customer_id


# ------------------------------------------------------------------ Shopify


def _shopify_tax(line: dict[str, Any]) -> float:
    return sum(_money(t.get("price")) for t in line.get("tax_lines") or [] if isinstance(t, dict))


def _shopify_line_discount(line: dict[str, Any]) -> float:
    allocations = [a for a in line.get("discount_allocations") or [] if isinstance(a, dict)]
    if allocations:
        return sum(_money(a.get("amount")) for a in allocations)
    return _money(line.get("total_discount"))


def shopify_rows(order: dict[str, Any], table: str) -> list[dict[str, Any]]:
    """Rows of ``table`` for one Shopify REST order; a test order gives none."""
    if order.get("test"):
        return []
    taxes_included = bool(order.get("taxes_included"))
    customer = order.get("customer") if isinstance(order.get("customer"), dict) else {}
    email = _email(order.get("email") or order.get("contact_email") or customer.get("email"))
    cid = _customer_id(customer.get("id"))
    oid = order.get("id")
    cancelled = bool(order.get("cancelled_at"))
    lines = [li for li in order.get("line_items") or [] if isinstance(li, dict)]
    refunds = [rf for rf in order.get("refunds") or [] if isinstance(rf, dict)]

    refunded_qty: dict[Any, int] = {}
    refunded_value: dict[Any, float] = {}
    for rf in refunds:
        for rli in rf.get("refund_line_items") or []:
            if not isinstance(rli, dict):
                continue
            lid = rli.get("line_item_id")
            value = _money(rli.get("subtotal"))
            if taxes_included:
                value -= _money(rli.get("total_tax"))
            refunded_qty[lid] = refunded_qty.get(lid, 0) + int(rli.get("quantity") or 0)
            refunded_value[lid] = refunded_value.get(lid, 0.0) + value

    if table == "order_lines":
        out = []
        for li in lines:
            qty = int(li.get("quantity") or 0)
            price = _money(li.get("price"))
            tax = _shopify_tax(li)
            gross = price * qty - (tax if taxes_included else 0.0)
            discount = _shopify_line_discount(li)
            out.append(
                {
                    "order_id": oid,
                    "line_id": li.get("id"),
                    "created_at": order.get("created_at"),
                    "customer_key": _key(email, cid),
                    "customer_id": cid,
                    "email": email,
                    "product_id": li.get("product_id"),
                    "variant_id": li.get("variant_id"),
                    "sku": li.get("sku") or None,
                    "product": li.get("title"),
                    "variant": li.get("variant_title") or None,
                    "quantity": qty,
                    "unit_price": _r(price),
                    "gross_sales": _r(gross),
                    "discount": _r(discount),
                    "refunded_quantity": refunded_qty.get(li.get("id"), 0),
                    "returns": _r(refunded_value.get(li.get("id"), 0.0)),
                    "net_sales": _r(gross - discount - refunded_value.get(li.get("id"), 0.0)),
                    "currency": order.get("currency"),
                    "cancelled": cancelled,
                    "counts_as_sale": not cancelled,
                }
            )
        return out

    if table == "refunds":
        out = []
        for rf in refunds:
            money = sum(
                _money(t.get("amount"))
                for t in rf.get("transactions") or []
                if isinstance(t, dict) and t.get("kind") == "refund" and t.get("status") == "success"
            )
            products = 0.0
            for rli in rf.get("refund_line_items") or []:
                if isinstance(rli, dict):
                    products += _money(rli.get("subtotal")) - (
                        _money(rli.get("total_tax")) if taxes_included else 0.0
                    )
            shipping = sum(
                -_money(a.get("amount"))
                for a in rf.get("order_adjustments") or []
                if isinstance(a, dict) and a.get("kind") == "shipping_refund"
            )
            out.append(
                {
                    "refund_id": rf.get("id"),
                    "order_id": oid,
                    "created_at": rf.get("created_at"),
                    "customer_key": _key(email, cid),
                    "refunded_amount": _r(money),
                    "returns": _r(products),
                    "shipping_refunded": _r(shipping),
                    "note": rf.get("note") or None,
                    "currency": order.get("currency"),
                }
            )
        return out

    gross = sum(
        _money(li.get("price")) * int(li.get("quantity") or 0)
        - (_shopify_tax(li) if taxes_included else 0.0)
        for li in lines
    )
    discounts = _money(order.get("total_discounts"))
    returns = sum(refunded_value.values())
    refunded_money = sum(r["refunded_amount"] for r in shopify_rows(order, "refunds"))
    shipping = _money(order.get("total_shipping_price_set"))
    if not shipping:
        shipping = sum(
            _money(s.get("price")) for s in order.get("shipping_lines") or [] if isinstance(s, dict)
        )
    return [
        {
            "order_id": oid,
            "order_number": order.get("name") or order.get("order_number"),
            "created_at": order.get("created_at"),
            "processed_at": order.get("processed_at"),
            "customer_key": _key(email, cid),
            "customer_id": cid,
            "email": email,
            "currency": order.get("currency"),
            "financial_status": order.get("financial_status"),
            "fulfillment_status": order.get("fulfillment_status"),
            "cancelled": cancelled,
            "cancelled_at": order.get("cancelled_at"),
            "cancel_reason": order.get("cancel_reason"),
            "counts_as_sale": not cancelled,
            "gross_sales": _r(gross),
            "discounts": _r(discounts),
            "returns": _r(returns),
            "net_sales": _r(gross - discounts - returns),
            "taxes": _r(_money(order.get("total_tax"))),
            "shipping": _r(shipping),
            "refunded_amount": _r(refunded_money),
            "total_price": _r(_money(order.get("total_price"))),
            "current_total_price": _r(_money(order.get("current_total_price"))),
            "taxes_included": taxes_included,
            "items": sum(int(li.get("quantity") or 0) for li in lines),
            "source_name": order.get("source_name"),
            "tags": order.get("tags") or None,
        }
    ]


# ------------------------------------------------------------------ WooCommerce


def _woo_identity(order: dict[str, Any]) -> tuple[str | None, str | None]:
    billing = order.get("billing") if isinstance(order.get("billing"), dict) else {}
    return _email(billing.get("email")), _customer_id(order.get("customer_id"))


def woo_rows(order: dict[str, Any], table: str) -> list[dict[str, Any]]:
    """Rows of ``table`` for one WooCommerce (wc/v3) order.

    WooCommerce lists refunds on the order only as totals (negative amounts, tax and shipping
    included), so ``returns`` on the order is that refunded money and lines carry no refund
    columns. Guest checkouts have ``customer_id`` 0: it is dropped and the billing e-mail is the
    identity, so guests are never merged into one customer. Trashed and draft orders are left out.
    """
    status = str(order.get("status") or "").lower()
    if status in ("trash", "checkout-draft", "draft"):
        return []
    email, cid = _woo_identity(order)
    oid = order.get("id")
    cancelled = status == "cancelled"
    is_sale = status not in _WOO_NOT_SALE
    lines = [li for li in order.get("line_items") or [] if isinstance(li, dict)]
    refunds = [rf for rf in order.get("refunds") or [] if isinstance(rf, dict)]
    created = order.get("date_created_gmt") or order.get("date_created")

    if table == "order_lines":
        out = []
        for li in lines:
            qty = int(li.get("quantity") or 0)
            gross = _money(li.get("subtotal"))
            total = _money(li.get("total"))
            out.append(
                {
                    "order_id": oid,
                    "line_id": li.get("id"),
                    "created_at": created,
                    "customer_key": _key(email, cid),
                    "customer_id": cid,
                    "email": email,
                    "product_id": li.get("product_id"),
                    "variant_id": li.get("variation_id") or None,
                    "sku": li.get("sku") or None,
                    "product": li.get("name"),
                    "quantity": qty,
                    "unit_price": _r(gross / qty) if qty else _r(_money(li.get("price"))),
                    "gross_sales": _r(gross),
                    "discount": _r(gross - total),
                    "net_sales": _r(total),
                    "currency": order.get("currency"),
                    "status": status,
                    "cancelled": cancelled,
                    "counts_as_sale": is_sale,
                }
            )
        return out

    if table == "refunds":
        return [
            {
                "refund_id": rf.get("id"),
                "order_id": oid,
                "customer_key": _key(email, cid),
                "refunded_amount": _r(abs(_money(rf.get("total")))),
                "reason": rf.get("reason") or None,
                "currency": order.get("currency"),
            }
            for rf in refunds
        ]

    gross = sum(_money(li.get("subtotal")) for li in lines)
    discounts = _money(order.get("discount_total"))
    refunded = sum(abs(_money(rf.get("total"))) for rf in refunds)
    return [
        {
            "order_id": oid,
            "order_number": order.get("number"),
            "created_at": created,
            "paid_at": order.get("date_paid_gmt") or order.get("date_paid"),
            "customer_key": _key(email, cid),
            "customer_id": cid,
            "email": email,
            "currency": order.get("currency"),
            "status": status,
            "cancelled": cancelled,
            "counts_as_sale": is_sale,
            "gross_sales": _r(gross),
            "discounts": _r(discounts),
            "returns": _r(refunded),
            "net_sales": _r(gross - discounts - refunded),
            "taxes": _r(_money(order.get("total_tax"))),
            "shipping": _r(_money(order.get("shipping_total"))),
            "refunded_amount": _r(refunded),
            "total_price": _r(_money(order.get("total"))),
            "prices_include_tax": bool(order.get("prices_include_tax")),
            "items": sum(int(li.get("quantity") or 0) for li in lines),
            "payment_method": order.get("payment_method") or None,
            "created_via": order.get("created_via") or None,
        }
    ]
