"""Which column of an orders table is the customer, the date, the amount ...

Detection is by column name (English and Spanish); the user can always override.
"""

from __future__ import annotations

import re
from collections.abc import Sequence

REQUIRED = ("customer", "date", "amount")
OPTIONAL = ("order_id", "product", "channel")
#: Columns that make revenue net and identity robust (all optional, detected by name too):
#: ``email`` (fallback identity for guest checkouts), ``status`` (cancelled / test / pending
#: orders are left out), ``test`` (a yes/no test-order flag), ``refund`` (amount refunded on the
#: order), ``tax`` and ``shipping`` (subtracted from a gross total), ``cost`` (cost of goods, for
#: margin) and ``currency`` (one currency per analysis).
NET = ("email", "status", "test", "refund", "tax", "shipping", "cost", "currency")
ROLES = REQUIRED + OPTIONAL + NET

_HINTS: dict[str, tuple[str, ...]] = {
    # ``customer_key``: the store connectors' identity (lower-case e-mail, else the customer id).
    "customer": (
        "customer_key", "customer_id", "customerid", "customer", "client_id", "cliente_id", "id_cliente",
        "cliente", "client", "email", "user_id", "userid", "buyer",
    ),
    "date": (
        "order_date", "orderdate", "fecha_pedido", "fecha", "date", "created_at", "createdat",
        "purchase_date", "ordered_at", "timestamp", "day",
    ),
    # Net amounts first (before tax and shipping, after discounts); a gross total is the fallback.
    "amount": (
        "net_sales", "current_subtotal_price", "subtotal_price", "subtotal", "net_amount",
        "importe_neto", "base_imponible", "neto", "amount", "importe", "revenue", "sales",
        "ventas", "current_total_price", "total_price", "order_total", "total", "grand_total",
        "price", "precio", "gross_sales",
    ),
    "order_id": (
        "order_id", "orderid", "order_number", "id_pedido", "pedido", "n_pedido", "invoice",
        "factura", "order_name", "order",
    ),
    "product": ("product", "producto", "sku", "item", "product_name", "articulo", "category"),
    "channel": ("channel", "canal", "source", "utm_source", "marketing_channel", "origen"),
    "email": ("email", "customer_email", "billing_email", "e_mail", "correo", "contact_email", "mail"),
    # ``counts_as_sale`` (store connectors) is true for a sale; the others name what is not.
    "status": (
        "counts_as_sale", "is_sale", "financial_status", "status", "order_status", "estado", "estado_pedido", "cancelled_at",
        "canceled_at", "cancelled", "canceled", "cancelado", "anulado",
    ),
    "test": ("test", "is_test", "test_order", "prueba", "pedido_prueba"),
    "refund": (
        "refunded_amount", "refund_amount", "total_refunded", "amount_refunded", "refunds_total",
        "importe_devuelto", "reembolso", "devolucion",
    ),
    "tax": ("total_tax", "taxes", "tax", "tax_total", "impuestos", "iva", "vat"),
    "shipping": (
        "total_shipping_price_set_shop_money_amount", "shipping_total", "shipping", "total_shipping",
        "shipping_price", "envio", "gastos_envio", "coste_envio",
    ),
    "cost": ("cost", "cogs", "total_cost", "product_cost", "coste", "costo", "cost_of_goods"),
    "currency": ("currency", "moneda", "divisa", "presentment_currency"),
}

#: The amount role never takes a column whose name says it is a part of the total.
_AMOUNT_NOT = ("refund", "tax", "ship", "discount", "envio", "impuesto", "devol", "cost", "coste")

#: Column names that are a gross total (tax and shipping included) or already net.
GROSS_NAMES = frozenset(
    {"total", "total_price", "current_total_price", "order_total", "grand_total", "gross_sales",
     "total_amount", "importe_total"}
)
#: Net amounts that already have the refunded products taken off (a refund column would count twice).
NET_OF_RETURNS = frozenset({"net_sales", "current_subtotal_price", "ventas_netas"})
NET_NAMES = frozenset(
    {"subtotal", "subtotal_price", "current_subtotal_price", "net_sales", "net_amount",
     "importe_neto", "base_imponible", "neto", "net", "ventas_netas"}
)


def amount_basis(column: str | None) -> str:
    """``gross`` | ``net`` | ``as_given`` from the amount column's name."""
    n = _norm(column or "")
    if n in GROSS_NAMES:
        return "gross"
    if n in NET_NAMES:
        return "net"
    return "as_given"


def _norm(name: str) -> str:
    return re.sub(r"[^a-z0-9_]+", "_", str(name).strip().lower()).strip("_")


def detect_mapping(columns: Sequence[str]) -> dict[str, str | None]:
    """Best guess ``role -> column`` (``None`` when nothing fits); no column is used twice."""
    normed = {c: _norm(c) for c in columns}
    used: set[str] = set()
    out: dict[str, str | None] = {}
    for role in ROLES:
        found: str | None = None
        for hint in _HINTS[role]:
            for col, n in normed.items():
                if col not in used and n == hint:
                    found = col
                    break
            if found:
                break
        # The extra columns are matched by exact name only: "test" or "mail" inside a longer
        # name is too likely to be something else.
        if role == "refund" and _norm(out.get("amount") or "") in NET_OF_RETURNS:
            out[role] = None
            continue
        if found is None and role not in NET:
            for hint in _HINTS[role]:
                for col, n in normed.items():
                    if col not in used and len(hint) >= 4 and hint in n:
                        if role == "amount" and any(x in n for x in _AMOUNT_NOT):
                            continue
                        found = col
                        break
                if found:
                    break
        if found:
            used.add(found)
        out[role] = found
    return out


def check_mapping(mapping: dict[str, str | None], columns: Sequence[str]) -> list[str]:
    """Problems with a mapping: ``missing:<role>``, ``unknown:<role>``, ``duplicate:<column>``."""
    problems: list[str] = []
    seen: dict[str, str] = {}
    for role in ROLES:
        col = mapping.get(role)
        if not col:
            if role in REQUIRED:
                problems.append(f"missing:{role}")
            continue
        if col not in columns:
            problems.append(f"unknown:{role}")
        elif col in seen:
            problems.append(f"duplicate:{col}")
        else:
            seen[col] = role
    return problems
