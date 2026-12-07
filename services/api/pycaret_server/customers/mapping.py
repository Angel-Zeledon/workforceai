"""Which column of an orders table is the customer, the date, the amount ...

Detection is by column name (English and Spanish); the user can always override.
"""

from __future__ import annotations

import re
from collections.abc import Sequence

REQUIRED = ("customer", "date", "amount")
OPTIONAL = ("order_id", "product", "channel")
ROLES = REQUIRED + OPTIONAL

_HINTS: dict[str, tuple[str, ...]] = {
    "customer": (
        "customer_id", "customerid", "customer", "client_id", "cliente_id", "id_cliente",
        "cliente", "client", "email", "user_id", "userid", "buyer",
    ),
    "date": (
        "order_date", "orderdate", "fecha_pedido", "fecha", "date", "created_at", "createdat",
        "purchase_date", "ordered_at", "timestamp", "day",
    ),
    "amount": (
        "total_price", "order_total", "total", "amount", "importe", "revenue", "sales",
        "ventas", "subtotal", "price", "precio", "net_sales", "gross_sales",
    ),
    "order_id": (
        "order_id", "orderid", "order_number", "id_pedido", "pedido", "n_pedido", "invoice",
        "factura", "order_name", "order",
    ),
    "product": ("product", "producto", "sku", "item", "product_name", "articulo", "category"),
    "channel": ("channel", "canal", "source", "utm_source", "marketing_channel", "origen"),
}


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
        if found is None:
            for hint in _HINTS[role]:
                for col, n in normed.items():
                    if col not in used and len(hint) >= 4 and hint in n:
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
