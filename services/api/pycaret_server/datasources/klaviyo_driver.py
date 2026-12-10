"""Klaviyo connector (email marketing): profiles and key events in, a score and a decision out.

The customer brings a *private API key* (scopes ``profiles:read``, ``events:read``,
``metrics:read``; ``profiles:write`` to send a score back). The host is fixed (``a.klaviyo.com``)
and every request carries ``Authorization: Klaviyo-API-Key <key>`` and a ``revision`` header
(``config.revision`` replaces the default). Pages follow the JSON:API cursor: the answer's
``links.next`` is the next page's full address.

Tables
------
``profiles``     one row per person: e-mail, id, country/city, dates, e-mail consent and whether the
                 address is suppressed (unsubscribed, bounced, marked as spam ...).
``orders``       the ``Placed Order`` events, shaped like the store connectors' ``orders`` table
                 (``order_id``, ``created_at``, ``customer_key``, ``net_sales``, ``counts_as_sale``).
                 Klaviyo only keeps the order value the shop sent, so ``net_sales`` is that value
                 (``net_sales_basis = "klaviyo_event_value"``); prefer the store connection for
                 exact net sales.
``email_opens``, ``email_clicks``, ``unsubscribes``
                 the ``Opened Email``, ``Clicked Email`` and ``Unsubscribed`` events (one row each).
``events``       any other metric: ``config.metric`` is its name.

Write-back (``push_tables = ("profiles",)``) sets ``properties.<field>`` on a profile with one
``PATCH /api/profiles/{id}``; a profile is found by its Klaviyo id or, with ``id_property="email"``,
by e-mail (looked up 100 at a time). Anyone whose e-mail is suppressed in Klaviyo is not written
(``skipped_ids``): Klaviyo would not send to them anyway and an unsubscribe is respected here too.
``clear=True`` removes the property (``meta.patch_properties.unset``), also for suppressed people.
"""

from __future__ import annotations

import re
import threading
from typing import Any

from pycaret_server.datasources.sql_guard import InvalidNameError
from pycaret_server.datasources.store_common import (
    PushResult,
    StoreApiError,
    StoreClient,
    StoreDriver,
    check_field,
    clean_value,
    json_body,
)

BASE = "https://a.klaviyo.com"
DEFAULT_REVISION = "2026-10-15"
_PROFILE_PAGE = 100
_EVENT_PAGE = 200
_LOOKUP = 100  # profiles asked for per lookup call
_REVISION = re.compile(r"\d{4}-\d{2}-\d{2}")
_ID = re.compile(r"[A-Za-z0-9_\-]{1,64}")
MAX_EVENT_PROPS = 30

#: Table -> the metric (name in Klaviyo) it reads.
METRIC_TABLES: dict[str, str] = {
    "orders": "Placed Order",
    "email_opens": "Opened Email",
    "email_clicks": "Clicked Email",
    "unsubscribes": "Unsubscribed",
}
TABLES = ("profiles", "orders", "email_opens", "email_clicks", "unsubscribes", "events")


def api_headers(secret_value: str | None, config: dict[str, Any]) -> dict[str, str]:
    key = (secret_value or "").strip()
    if not key:
        raise InvalidNameError("Add the private API key: the connection has no credentials saved.")
    revision = str(config.get("revision") or DEFAULT_REVISION).strip()
    if not _REVISION.fullmatch(revision):
        raise InvalidNameError("The API revision must look like 2026-10-15.")
    return {
        "Authorization": f"Klaviyo-API-Key {key}",
        "revision": revision,
        "Accept": "application/vnd.api+json",
        "Content-Type": "application/vnd.api+json",
    }


def _since(config: dict[str, Any]) -> str | None:
    raw = str(config.get("since") or "").strip()
    if not raw:
        return None
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", raw):
        raise InvalidNameError("The start date must look like 2026-01-31.")
    return f"{raw}T00:00:00+00:00"


def _email(value: Any) -> str | None:
    text = str(value or "").strip().lower()
    return text if "@" in text else None


def _num(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        return round(float(value), 2)
    except (TypeError, ValueError):
        return None


def suppression_of(attrs: dict[str, Any]) -> list[dict[str, Any]]:
    """The e-mail marketing suppression entries of a profile's ``subscriptions`` (may be empty)."""
    subs = attrs.get("subscriptions") if isinstance(attrs.get("subscriptions"), dict) else {}
    email = subs.get("email") if isinstance(subs.get("email"), dict) else {}
    marketing = email.get("marketing") if isinstance(email.get("marketing"), dict) else {}
    out = marketing.get("suppression")
    return [s for s in out if isinstance(s, dict)] if isinstance(out, list) else []


def profile_row(item: dict[str, Any]) -> dict[str, Any]:
    attrs = item.get("attributes") if isinstance(item.get("attributes"), dict) else {}
    subs = attrs.get("subscriptions") if isinstance(attrs.get("subscriptions"), dict) else {}
    email = subs.get("email") if isinstance(subs.get("email"), dict) else {}
    marketing = email.get("marketing") if isinstance(email.get("marketing"), dict) else {}
    sup = suppression_of(attrs)
    loc = attrs.get("location") if isinstance(attrs.get("location"), dict) else {}
    props = attrs.get("properties") if isinstance(attrs.get("properties"), dict) else {}
    mail = _email(attrs.get("email"))
    return {
        "profile_id": item.get("id"),
        "customer_key": mail or (str(attrs.get("external_id")) if attrs.get("external_id") else None) or item.get("id"),
        "email": mail,
        "external_id": attrs.get("external_id") or None,
        "country": loc.get("country") or None,
        "city": loc.get("city") or None,
        "created": attrs.get("created"),
        "updated": attrs.get("updated"),
        "email_consent": marketing.get("consent") or None,
        "email_can_receive_marketing": marketing.get("can_receive_email_marketing"),
        "email_suppressed": bool(sup),
        "email_suppression_reason": (sup[0].get("reason") if sup else None),
        "email_suppressed_at": (sup[0].get("timestamp") if sup else None),
        "mymlflow_score": props.get("mymlflow_score"),
        "mymlflow_decision": props.get("mymlflow_decision"),
    }


def event_rows(
    items: list[dict[str, Any]],
    included: dict[str, dict[str, Any]],
    table: str,
    metric_name: str,
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for ev in items:
        attrs = ev.get("attributes") if isinstance(ev.get("attributes"), dict) else {}
        props = attrs.get("event_properties") if isinstance(attrs.get("event_properties"), dict) else {}
        rel = ((ev.get("relationships") or {}).get("profile") or {}).get("data") or {}
        pid = rel.get("id") if isinstance(rel, dict) else None
        pattrs = (included.get(str(pid)) or {}).get("attributes") or {}
        mail = _email(pattrs.get("email"))
        ext = pattrs.get("external_id")
        key = mail or (str(ext) if ext else None) or (str(pid) if pid else None)
        when = attrs.get("datetime") or None
        if table == "orders":
            value = _num(props.get("$value"))
            items_list = props.get("Items") if isinstance(props.get("Items"), list) else None
            names = props.get("ItemNames") if isinstance(props.get("ItemNames"), list) else None
            codes = props.get("Discount Codes")
            rows.append(
                {
                    "order_id": str(props.get("OrderId") or props.get("$event_id") or ev.get("id")),
                    "event_id": ev.get("id"),
                    "created_at": when,
                    "customer_key": key,
                    "profile_id": pid,
                    "email": mail,
                    "currency": props.get("$currency_code") or props.get("Currency") or None,
                    "total_price": value,
                    "net_sales": value,
                    "net_sales_basis": "klaviyo_event_value",
                    "items": len(items_list) if items_list is not None else (len(names) if names is not None else None),
                    "discount_codes": len(codes) if isinstance(codes, list) else None,
                    "cancelled": False,
                    "counts_as_sale": value is not None and value >= 0,
                }
            )
            continue
        row: dict[str, Any] = {
            "event_id": ev.get("id"),
            "metric": metric_name,
            "created_at": when,
            "customer_key": key,
            "profile_id": pid,
            "email": mail,
        }
        kept = 0
        for k, v in props.items():
            if kept >= MAX_EVENT_PROPS:
                break
            if isinstance(v, str | int | float | bool) and not str(k).startswith("$"):
                name = "prop_" + re.sub(r"[^a-z0-9]+", "_", str(k).lower()).strip("_")[:50]
                row[name] = v if not isinstance(v, str) else v[:200]
                kept += 1
        rows.append(row)
    return rows


class KlaviyoDriver(StoreDriver):
    kind = "klaviyo"
    tables = TABLES
    push_tables = ("profiles",)
    min_interval = 0.1  # steady limit of profile calls: 750 per minute

    def __init__(self) -> None:
        # The driver is shared by all requests: what a walk learns lives per thread.
        self._state = threading.local()

    def _client(self, config: dict[str, Any], secret_value: str | None) -> StoreClient:
        return StoreClient(BASE, api_headers(secret_value, config), min_interval=self.min_interval)

    def _probe_request(self, config: dict[str, Any]) -> tuple[str, dict[str, Any] | None]:  # noqa: ARG002
        return f"{BASE}/api/profiles", {"page[size]": 1, "fields[profile]": "email"}

    # -- metric lookup -------------------------------------------------------------------
    def _metric_name(self, config: dict[str, Any], table: str) -> str:
        if table in METRIC_TABLES:
            return METRIC_TABLES[table]
        name = str(config.get("metric") or "").strip()
        if not name or len(name) > 120 or any(ord(c) < 32 for c in name):
            raise InvalidNameError("Name the metric to read (for example Started Checkout).")
        return name

    def _metric_id(self, client: StoreClient, name: str) -> str:
        url: str | None = f"{BASE}/api/metrics"
        params: dict[str, Any] | None = {"fields[metric]": "name"}
        seen: set[str] = set()
        while url:
            body = json_body(client.request("GET", url, params))
            for m in body.get("data") or []:
                if isinstance(m, dict) and str((m.get("attributes") or {}).get("name", "")).lower() == name.lower():
                    mid = str(m.get("id") or "")
                    if not _ID.fullmatch(mid):
                        raise StoreApiError("Klaviyo answered in an unexpected shape.")
                    return mid
            nxt = (body.get("links") or {}).get("next") if isinstance(body, dict) else None
            if not nxt or nxt in seen:
                break
            seen.add(nxt)
            url, params = nxt, None
        raise StoreApiError(
            f"This Klaviyo account has no metric called {name!r}. Klaviyo only has it once the "
            "events have been sent (for example by the store integration)."
        )

    def _start(
        self, client: StoreClient, config: dict[str, Any], table: str, page_size: int | None
    ) -> tuple[str, dict[str, Any] | None]:
        if table == "profiles":
            return self._first_request(config, table, page_size)
        name = self._metric_name(config, table)
        mid = self._metric_id(client, name)
        self._state.metric = name
        filters = [f'equals(metric_id,"{mid}")']
        since = _since(config)
        if since:
            filters.append(f"greater-or-equal(datetime,{since})")
        return (
            f"{BASE}/api/events",
            {
                "filter": ",".join(filters),
                "include": "profile",
                "fields[profile]": "email,external_id",
                "sort": "datetime",
                "page[size]": min(page_size or _EVENT_PAGE, _EVENT_PAGE),
            },
        )

    def _first_request(
        self, config: dict[str, Any], table: str, page_size: int | None
    ) -> tuple[str, dict[str, Any] | None]:
        if table != "profiles":
            raise NotImplementedError  # events go through _start (needs the metric id)
        params: dict[str, Any] = {
            "page[size]": min(page_size or _PROFILE_PAGE, _PROFILE_PAGE),
            "fields[profile]": "email,external_id,created,updated,location,properties,subscriptions",
            "additional-fields[profile]": "subscriptions",
        }
        since = _since(config)
        if since:
            params["filter"] = f"greater-than(updated,{since})"
        return f"{BASE}/api/profiles", params

    def _extract(self, table: str, body: Any) -> list[dict[str, Any]]:  # noqa: ARG002
        data = body.get("data") if isinstance(body, dict) else None
        if not isinstance(data, list):
            raise StoreApiError("Klaviyo answered in an unexpected shape.")
        batch = [r for r in data if isinstance(r, dict)]
        if table != "profiles":
            # Keep the profiles that came with the page next to the events (read by _shape).
            inc = body.get("included") if isinstance(body.get("included"), list) else []
            self._state.included = {
                str(i.get("id")): i for i in inc if isinstance(i, dict) and i.get("type") == "profile"
            }
        return batch

    def _shape(self, table: str, batch: list[dict[str, Any]]) -> list[dict[str, Any]]:
        if table == "profiles":
            return [profile_row(p) for p in batch]
        name = getattr(self._state, "metric", table)
        return event_rows(batch, getattr(self._state, "included", {}), table, name)

    def _next(self, resp: Any, body: Any, rows: list[Any], url: str, params: Any):  # noqa: ARG002
        nxt = (body.get("links") or {}).get("next") if isinstance(body, dict) else None
        return (str(nxt), None) if nxt else None

    # -- write-back ----------------------------------------------------------------------
    def _lookup(
        self, client: StoreClient, ids: list[str], by_email: bool
    ) -> dict[str, tuple[str, bool]]:
        """``{asked id: (profile id, suppressed)}`` for the profiles Klaviyo knows."""
        found: dict[str, tuple[str, bool]] = {}
        for start in range(0, len(ids), _LOOKUP):
            part = ids[start : start + _LOOKUP]
            field_name = "email" if by_email else "id"
            quoted = ",".join('"' + v.replace('"', "") + '"' for v in part)
            body = json_body(
                client.request(
                    "GET",
                    f"{BASE}/api/profiles",
                    {
                        "filter": f"any({field_name},[{quoted}])",
                        "page[size]": _LOOKUP,
                        "fields[profile]": "email,subscriptions",
                        "additional-fields[profile]": "subscriptions",
                    },
                )
            )
            for item in body.get("data") or []:
                if not isinstance(item, dict):
                    continue
                attrs = item.get("attributes") or {}
                asked = (_email(attrs.get("email")) or "") if by_email else str(item.get("id"))
                found[asked] = (str(item.get("id")), bool(suppression_of(attrs)))
        return found

    def push(
        self,
        *,
        config: dict[str, Any],  # noqa: ARG002
        secret_value: str | None,
        table: str,  # noqa: ARG002
        field_name: str,
        records: list[dict[str, str]],
        id_property: str | None = None,
        clear: bool = False,
    ) -> PushResult:
        field = check_field(field_name)
        if id_property not in (None, "", "email"):
            raise InvalidNameError('The id property can only be "email".')
        by_email = id_property == "email"
        result = PushResult(total=len(records))
        with self._client({}, secret_value) as client:
            asked = [str(r["id"]).strip().lower() if by_email else str(r["id"]).strip() for r in records]
            valid = [a for a in asked if (("@" in a) if by_email else _ID.fullmatch(a))]
            known = self._lookup(client, list(dict.fromkeys(valid)), by_email) if valid else {}
            for rec, key in zip(records, asked, strict=True):
                rid = str(rec["id"])
                try:
                    if key not in known:
                        raise InvalidNameError(
                            "No profile with this "
                            + ("e-mail" if by_email else "id")
                            + " in Klaviyo."
                        )
                    pid, suppressed = known[key]
                    if suppressed and not clear:
                        result.skipped_ids.append(rid)
                        continue
                    attributes: dict[str, Any] = {}
                    data: dict[str, Any] = {"type": "profile", "id": pid, "attributes": attributes}
                    if clear:
                        data["meta"] = {"patch_properties": {"unset": [field]}}
                    else:
                        attributes["properties"] = {field: clean_value(rec["value"])}
                    client.request("PATCH", f"{BASE}/api/profiles/{pid}", None, {"data": data})
                    result.updated += 1
                except StoreApiError as exc:
                    if exc.status in (401, 403, 429) or (exc.status or 0) >= 500:
                        raise
                    result.fail(rid, str(exc))
                except InvalidNameError as exc:
                    result.fail(rid, str(exc))
        return result
