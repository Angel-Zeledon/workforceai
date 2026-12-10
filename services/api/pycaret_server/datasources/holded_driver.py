"""Holded connector (Spanish ERP / invoicing), read only: contacts and sales documents.

The customer brings an API key (Holded: Configuration > More > Developers); it travels in the
``key`` header. The host is fixed (``api.holded.com``, invoicing API ``/api/invoicing/v1``).

Tables
------
``contacts``    one row per contact: id, name, e-mail, tax id, type, country.
``orders``      invoices and simplified invoices (``salesreceipt``) with the meaning of a sales report:
                ``net_sales`` is the amount **without VAT** (Holded's ``subtotal``), drafts and cancelled
                documents are flagged ``counts_as_sale = false``, and a credit note that points at an
                invoice (``from.id``) is taken off that invoice (``returns``, ``net_sales``).
                ``customer_key`` is the contact's e-mail in lower case, else the contact id.
``order_lines`` one row per product line (units, unit price, discount %, VAT %, net amount).
``refunds``     credit notes (``creditnote``): one row each, positive ``refunded_amount`` without VAT.

Holded paginates with ``page``; the walk stops on an empty page or on a page that brings nothing new
(some lists answer in full whatever ``page`` says), so it cannot loop. ``config.since`` (2026-01-31)
becomes ``starttmp`` on documents. ``config.cancelled_status`` (list of Holded status numbers or
words) says which ``status`` values mean cancelled; text such as "cancelled" / "anulada" always does.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import Any

from pycaret_server.datasources.sql_guard import InvalidNameError
from pycaret_server.datasources.store_common import (
    StoreApiError,
    StoreClient,
    StoreDriver,
    json_body,
    to_frame,
)

BASE = "https://api.holded.com/api/invoicing/v1"
SALE_TYPES = ("invoice", "salesreceipt")
CREDIT_TYPE = "creditnote"
_CANCELLED_WORDS = {"cancelled", "canceled", "cancelado", "cancelada", "anulado", "anulada", "void", "voided"}


def _num(value: Any) -> float:
    try:
        return float(value) if not isinstance(value, bool) and value not in (None, "") else 0.0
    except (TypeError, ValueError):
        return 0.0


def _r(value: float) -> float:
    return round(value + 0.0, 2)


def _iso(value: Any) -> str | None:
    """Holded dates are unix seconds (number or text)."""
    try:
        return datetime.fromtimestamp(float(value), UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    except (TypeError, ValueError, OverflowError, OSError):
        return None


def _email(value: Any) -> str | None:
    text = str(value or "").strip().lower()
    return text if "@" in text else None


def _since_ts(config: dict[str, Any]) -> int | None:
    raw = str(config.get("since") or "").strip()
    if not raw:
        return None
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", raw):
        raise InvalidNameError("The start date must look like 2026-01-31.")
    return int(datetime.fromisoformat(raw).replace(tzinfo=UTC).timestamp())


def _cancelled_set(config: dict[str, Any]) -> set[str]:
    raw = config.get("cancelled_status") or []
    items = raw if isinstance(raw, list) else str(raw).split(",")
    return {str(i).strip().lower() for i in items if str(i).strip()} | _CANCELLED_WORDS


def _is_draft(doc: dict[str, Any]) -> bool:
    d = doc.get("draft")
    return d not in (None, "", 0, "0", False)


def _line_net(line: dict[str, Any]) -> float:
    units = _num(line.get("units")) or 1.0
    return units * _num(line.get("price")) * (1 - _num(line.get("discount")) / 100.0)


def doc_net(doc: dict[str, Any]) -> float:
    """Amount without VAT: Holded's ``subtotal``, else the sum of the lines."""
    if doc.get("subtotal") not in (None, ""):
        return abs(_num(doc.get("subtotal")))
    return abs(sum(_line_net(li) for li in doc.get("products") or [] if isinstance(li, dict)))


def sale_rows(
    doc: dict[str, Any],
    table: str,
    emails: dict[str, str],
    credited: dict[str, float],
    cancelled: set[str],
) -> list[dict[str, Any]]:
    contact = str(doc.get("contact") or "").strip() or None
    mail = emails.get(contact or "")
    key = mail or contact
    status = doc.get("status")
    is_cancelled = str(status).strip().lower() in cancelled
    draft = _is_draft(doc)
    counts = not draft and not is_cancelled
    oid = doc.get("id")
    created = _iso(doc.get("date"))
    if table == "order_lines":
        out = []
        for i, li in enumerate(x for x in doc.get("products") or [] if isinstance(x, dict)):
            gross = _num(li.get("units") or 1) * _num(li.get("price"))
            net = _line_net(li)
            out.append(
                {
                    "order_id": oid,
                    "line_id": li.get("lineId") or f"{oid}-{i}",
                    "created_at": created,
                    "customer_key": key,
                    "email": mail,
                    "product_id": li.get("productId") or None,
                    "sku": li.get("sku") or None,
                    "product": li.get("name"),
                    "quantity": _num(li.get("units") or 1),
                    "unit_price": _r(_num(li.get("price"))),
                    "gross_sales": _r(gross),
                    "discount": _r(gross - net),
                    "vat_rate": _num(li.get("tax")),
                    "net_sales": _r(net),
                    "currency": doc.get("currency"),
                    "cancelled": is_cancelled,
                    "counts_as_sale": counts,
                }
            )
        return out
    net = doc_net(doc)
    returns = credited.get(str(oid), 0.0)
    lines = [li for li in doc.get("products") or [] if isinstance(li, dict)]
    return [
        {
            "order_id": oid,
            "order_number": doc.get("docNumber"),
            "document_type": doc.get("_doctype"),
            "created_at": created,
            "customer_key": key,
            "customer_id": contact,
            "email": mail,
            "contact_name": doc.get("contactName"),
            "currency": doc.get("currency"),
            "status": status,
            "draft": draft,
            "cancelled": is_cancelled,
            "counts_as_sale": counts,
            "gross_sales": _r(net),
            "returns": _r(returns),
            "net_sales": _r(net - returns),
            "taxes": _r(max(abs(_num(doc.get("total"))) - net, 0.0)),
            "total_price": _r(abs(_num(doc.get("total")))),
            "items": sum(_num(li.get("units") or 1) for li in lines),
        }
    ]


def refund_row(doc: dict[str, Any], emails: dict[str, str]) -> dict[str, Any]:
    contact = str(doc.get("contact") or "").strip() or None
    mail = emails.get(contact or "")
    src = doc.get("from") if isinstance(doc.get("from"), dict) else {}
    return {
        "refund_id": doc.get("id"),
        "order_id": src.get("id") or None,
        "created_at": _iso(doc.get("date")),
        "customer_key": mail or contact,
        "refunded_amount": _r(doc_net(doc)),
        "returns": _r(doc_net(doc)),
        "document_number": doc.get("docNumber"),
        "draft": _is_draft(doc),
        "currency": doc.get("currency"),
    }


class HoldedDriver(StoreDriver):
    kind = "holded"
    tables = ("contacts", "orders", "order_lines", "refunds")
    push_tables = ()
    min_interval = 0.2

    def _client(self, config: dict[str, Any], secret_value: str | None) -> StoreClient:  # noqa: ARG002
        key = (secret_value or "").strip()
        if not key:
            raise InvalidNameError("Add the API key: the connection has no credentials saved.")
        return StoreClient(BASE, {"key": key, "Accept": "application/json"}, min_interval=self.min_interval)

    def _probe_request(self, config: dict[str, Any]) -> tuple[str, dict[str, Any] | None]:  # noqa: ARG002
        return f"{BASE}/contacts", {"page": 1}

    # The template walk is not used: documents come from several lists.
    def _first_request(self, config, table, page_size):  # noqa: ANN001, ARG002
        raise NotImplementedError

    def _extract(self, table, body):  # noqa: ANN001, ARG002
        raise NotImplementedError

    def _next(self, resp, body, rows, url, params):  # noqa: ANN001, ARG002
        raise NotImplementedError

    def _walk(self, client: StoreClient, path: str, params: dict[str, Any], *, preview: bool) -> list[dict[str, Any]]:
        from pycaret_server.config import get_settings

        s = get_settings()
        out: list[dict[str, Any]] = []
        seen: set[str] = set()
        for page in range(1, s.store_connector_max_pages + 1):
            body = json_body(client.request("GET", f"{BASE}/{path}", {**params, "page": page}))
            if not isinstance(body, list):
                raise StoreApiError("Holded answered in an unexpected shape. Check the API key.")
            fresh = [r for r in body if isinstance(r, dict) and str(r.get("id")) not in seen]
            if not fresh:
                return out
            seen.update(str(r.get("id")) for r in fresh)
            out.extend(fresh)
            if preview:
                return out
            if len(out) > s.upload_max_rows:
                raise StoreApiError(
                    f"There are more than {s.upload_max_rows:,} rows; narrow it with a start date."
                )
        raise StoreApiError(
            f"There are more than {s.store_connector_max_pages} pages of data; narrow it with a start date."
        )

    def _read(self, config: dict[str, Any], secret_value: str | None, *, preview: bool) -> list[dict[str, Any]]:
        table = self._table(config)
        start = _since_ts(config)
        doc_params: dict[str, Any] = {"starttmp": start} if start else {}
        with self._client(config, secret_value) as client:
            if table == "contacts":
                return [
                    {
                        "contact_id": c.get("id"),
                        "name": c.get("name"),
                        "trade_name": c.get("tradeName") or None,
                        "email": _email(c.get("email")),
                        "tax_id": c.get("vatnumber") or c.get("code") or None,
                        "type": c.get("type") or None,
                        "is_person": c.get("isperson"),
                        "country": c.get("billAddress", {}).get("country") if isinstance(c.get("billAddress"), dict) else c.get("country"),
                        "created_at": _iso(c.get("createdAt")),
                    }
                    for c in self._walk(client, "contacts", {}, preview=preview)
                ]
            contacts = self._walk(client, "contacts", {}, preview=preview)
            emails = {
                str(c.get("id")): m for c in contacts if (m := _email(c.get("email"))) is not None
            }
            if table == "refunds":
                credit = self._walk(client, f"documents/{CREDIT_TYPE}", doc_params, preview=preview)
                return [
                    refund_row(d, emails) for d in credit if not _is_draft(d)
                ][: 100 if preview else None]
            credited: dict[str, float] = {}
            if not preview:
                for cn in self._walk(client, f"documents/{CREDIT_TYPE}", doc_params, preview=False):
                    src = cn.get("from") if isinstance(cn.get("from"), dict) else {}
                    if src.get("id") and not _is_draft(cn):
                        credited[str(src["id"])] = credited.get(str(src["id"]), 0.0) + doc_net(cn)
            cancelled = _cancelled_set(config)
            rows: list[dict[str, Any]] = []
            for doctype in SALE_TYPES:
                for doc in self._walk(client, f"documents/{doctype}", doc_params, preview=preview):
                    doc["_doctype"] = doctype
                    rows.extend(sale_rows(doc, table, emails, credited, cancelled))
            return rows[:100] if preview else rows

    def read_full(self, *, config: dict[str, Any], secret_value: str | None) -> Any:
        return to_frame(self._read(config, secret_value, preview=False))
