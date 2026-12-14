"""HubSpot connector: contacts, companies and deals from the CRM v3 objects API.

The customer brings a *private app token* (read scopes ``crm.objects.<x>.read``). The host is
fixed (``api.hubapi.com``). Pages are 100 rows and follow ``paging.next.after``. HubSpot only
returns the properties asked for, so each object has a short default list; ``config.properties``
replaces it (at most 50 names). Write-back sets one custom contact property per record through
the batch update endpoint (100 per call).
"""

from __future__ import annotations

import re
from typing import Any

from pycaret_server.datasources.sql_guard import InvalidNameError
from pycaret_server.datasources.store_common import (
    PushResult,
    StoreApiError,
    StoreClient,
    StoreDriver,
    bearer,
    check_field,
    clean_value,
    json_body,
)

BASE = "https://api.hubapi.com"
_PAGE = 100
_BATCH = 100
MAX_PROPERTIES = 50
_PROP = re.compile(r"[A-Za-z][A-Za-z0-9_]{0,99}")

DEFAULT_PROPERTIES: dict[str, tuple[str, ...]] = {
    "contacts": (
        "email",
        "firstname",
        "lastname",
        "phone",
        "company",
        "lifecyclestage",
        "hs_lead_status",
        "hs_analytics_source",
        "createdate",
    ),
    "companies": (
        "name",
        "domain",
        "industry",
        "numberofemployees",
        "annualrevenue",
        "lifecyclestage",
        "city",
        "country",
        "createdate",
    ),
    "deals": (
        "dealname",
        "amount",
        "dealstage",
        "pipeline",
        "closedate",
        "hs_is_closed_won",
        "createdate",
    ),
}


def _properties(config: dict[str, Any], table: str) -> list[str]:
    raw = config.get("properties")
    if raw in (None, "", []):
        return list(DEFAULT_PROPERTIES[table])
    names = raw.split(",") if isinstance(raw, str) else raw
    if not isinstance(names, list):
        raise InvalidNameError("The properties must be a list of property names.")
    out = [str(n).strip() for n in names if str(n).strip()]
    if len(out) > MAX_PROPERTIES or not all(_PROP.fullmatch(n) for n in out):
        raise InvalidNameError(
            f"Use up to {MAX_PROPERTIES} property names made of letters, digits and _."
        )
    return out


class HubSpotDriver(StoreDriver):
    kind = "hubspot"
    tables = ("contacts", "companies", "deals")
    push_tables = ("contacts",)
    min_interval = 0.11  # private apps: 100 calls per 10 seconds

    def _client(self, config: dict[str, Any], secret_value: str | None) -> StoreClient:  # noqa: ARG002
        return StoreClient(
            BASE, bearer(secret_value, what="private app token"), min_interval=self.min_interval
        )

    def _probe_request(self, config: dict[str, Any]) -> tuple[str, dict[str, Any] | None]:  # noqa: ARG002
        return f"{BASE}/crm/v3/objects/contacts", {"limit": 1}

    def _first_request(
        self, config: dict[str, Any], table: str, page_size: int | None
    ) -> tuple[str, dict[str, Any] | None]:
        return (
            f"{BASE}/crm/v3/objects/{table}",
            {
                "limit": min(page_size or _PAGE, _PAGE),
                "properties": ",".join(_properties(config, table)),
            },
        )

    def _extract(self, table: str, body: Any) -> list[dict[str, Any]]:  # noqa: ARG002
        results = body.get("results") if isinstance(body, dict) else None
        if not isinstance(results, list):
            raise StoreApiError("HubSpot answered in an unexpected shape.")
        rows = []
        for r in results:
            if isinstance(r, dict):
                props = r.get("properties") if isinstance(r.get("properties"), dict) else {}
                rows.append(
                    {
                        "id": r.get("id"),
                        **props,
                        "createdAt": r.get("createdAt"),
                        "updatedAt": r.get("updatedAt"),
                    }
                )
        return rows

    def _next(self, resp: Any, body: Any, rows: list[Any], url: str, params: Any):  # noqa: ARG002
        after = (((body or {}).get("paging") or {}).get("next") or {}).get("after")
        if after in (None, ""):
            return None
        return url, {**(params or {}), "after": str(after)}

    def push(
        self,
        *,
        config: dict[str, Any],  # noqa: ARG002
        secret_value: str | None,
        table: str,
        field_name: str,
        records: list[dict[str, str]],
        id_property: str | None = None,
        clear: bool = False,
    ) -> PushResult:
        """Set one existing property on contacts; ``id_property="email"`` allows email ids.

        ``clear=True`` empties the property (HubSpot clears a property set to an empty string).
        """
        field = check_field(field_name)
        if id_property not in (None, "", "email"):
            raise InvalidNameError('The id property can only be "email".')
        result = PushResult(total=len(records))
        url = f"{BASE}/crm/v3/objects/{table}/batch/update"
        with self._client({}, secret_value) as client:
            for start in range(0, len(records), _BATCH):
                chunk = records[start : start + _BATCH]
                inputs: list[dict[str, Any]] = []
                for rec in chunk:
                    rid = str(rec["id"])
                    try:
                        value = "" if clear else clean_value(rec["value"])
                    except InvalidNameError as exc:
                        result.fail(rid, str(exc))
                        continue
                    item: dict[str, Any] = {"id": rid, "properties": {field: value}}
                    if id_property:
                        item["idProperty"] = id_property
                    inputs.append(item)
                if not inputs:
                    continue
                try:
                    body = json_body(client.request("POST", url, None, {"inputs": inputs}))
                except StoreApiError as exc:
                    if exc.status in (401, 403, 429):
                        raise
                    for item in inputs:
                        result.fail(str(item["id"]), str(exc))
                    continue
                errors = body.get("errors") if isinstance(body, dict) else None
                failed = len(errors) if isinstance(errors, list) else 0
                for err in errors or []:
                    ids = ((err or {}).get("context") or {}).get("ids") or ["?"]
                    result.fail(str(ids[0]), str((err or {}).get("message") or "failed")[:200])
                result.updated += max(len(inputs) - failed, 0)
        return result
