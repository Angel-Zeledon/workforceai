"""Elasticsearch and OpenSearch connectors, over plain HTTPS (``httpx``, a core dependency).

Both speak the same REST dialect for what a read needs, so one driver serves both and neither
vendor client is installed. Every request goes through the egress-guarded client (the checked
IP is dialled, redirects and DNS rebinding included) and only read paths are allowed:
``_cat/indices``, ``_search`` (+ scroll), ``_count`` and ``_mapping``. Query DSL that runs
scripts is refused. The schema is inferred from a sample of hits.
"""

from __future__ import annotations

import re
from collections.abc import Iterator, Mapping
from typing import Any

from pycaret_server.connectors import common, errors as cerr, netutil
from pycaret_server.connectors.document import DocumentDriver, Increment
from pycaret_server.datasources._sql_common import checked_port
from pycaret_server.datasources.sql_guard import InvalidNameError

BANNED_KEYS = frozenset(
    {"script", "script_fields", "runtime_mappings", "scripted_metric", "painless", "script_score",
     "inline", "source_script"}
)
_INDEX = re.compile(r"[A-Za-z0-9_.*,-]{1,255}")
_ALLOWED = re.compile(
    r"^/(?:|_cat/indices|_search/scroll|[A-Za-z0-9_.*,-]+/(?:_search|_count|_mapping))$"
)
_PAGE = 1000
_SCROLL = "2m"


def _truthy(v: Any, default: bool = False) -> bool:
    if v in (None, ""):
        return default
    return str(v).strip().lower() in ("1", "true", "yes", "on")


def _new_client(base_url: str, headers: dict[str, str], auth: Any, verify: bool) -> Any:
    """The egress-guarded HTTP client (replaced by tests)."""
    from pycaret_server.security.egress import guarded_http_client

    return guarded_http_client(
        base_url=base_url,
        headers=headers,
        auth=auth,
        verify=verify,
        timeout=float(common.query_timeout_s()),
        follow_redirects=False,
    )


def build_query(config: Mapping[str, Any], increment: Increment | None) -> dict[str, Any]:
    flt = common.json_option(config.get("filter"), what="filter") or {"match_all": {}}
    if not isinstance(flt, dict):
        raise cerr.coded(cerr.INVALID_FILTER, "The filter must be a JSON object.", detail=True)
    common.reject_operators(flt, BANNED_KEYS)
    if increment is None:
        return flt
    rng = {"range": {increment.key: {"gt": increment.after}}}
    return {"bool": {"must": [flt], "filter": [rng]}}


def flatten_mapping(props: Mapping[str, Any], prefix: str = "") -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    for name, spec in props.items():
        full = f"{prefix}{name}"
        if isinstance(spec, Mapping) and "properties" in spec:
            out += flatten_mapping(spec["properties"], full + ".")
        elif isinstance(spec, Mapping):
            out.append((full, str(spec.get("type", "object"))))
    return out


class ElasticsearchDriver(DocumentDriver):
    kind = "elasticsearch"
    target_key = "index"
    default_port = 9200
    #: Header scheme for a secret without ``:`` (API key for Elasticsearch, bearer for OpenSearch).
    token_scheme = "ApiKey"

    def _connect(self, config: dict[str, Any], secret: str | None) -> Any:
        host = netutil.check_host_port(config.get("host"), config.get("port") or self.default_port)
        port = checked_port(config.get("port") or self.default_port)
        scheme = str(config.get("scheme") or "https").lower()
        if scheme not in ("http", "https"):
            raise InvalidNameError("The scheme must be http or https.")
        shown = f"[{host}]" if ":" in host else host
        headers = {"Accept": "application/json"}
        auth = None
        if secret:
            if ":" in secret:
                user, _, pw = secret.partition(":")
                auth = (user, pw)
            else:
                headers["Authorization"] = f"{self.token_scheme} {secret.strip()}"
        return _new_client(
            f"{scheme}://{shown}:{port}", headers, auth, _truthy(config.get("verify_tls"), True)
        )

    def _request(self, client: Any, method: str, path: str, **kw: Any) -> Any:
        if method not in ("GET", "POST") or not _ALLOWED.match(path):
            raise InvalidNameError("That request is not allowed for a read-only connector.")
        resp = client.request(method, path, **kw)
        resp.raise_for_status()
        return resp.json()

    def _index(self, name: Any) -> str:
        text = str(name or "").strip()
        if not _INDEX.fullmatch(text) or text in (".", ".."):
            raise InvalidNameError("The index name may only contain letters, digits and _ . - * ,")
        return text

    def _ping(self, client: Any, config: dict[str, Any]) -> None:
        self._request(client, "GET", "/")

    def _names(self, client: Any, config: dict[str, Any]) -> list[str]:
        rows = self._request(client, "GET", "/_cat/indices", params={"format": "json", "h": "index"})
        names = [str(r["index"]) for r in rows if isinstance(r, Mapping) and r.get("index")]
        if not _truthy(config.get("include_hidden")):
            names = [n for n in names if not n.startswith(".")]
        return names

    def _estimate(self, client: Any, config: dict[str, Any], target: str) -> int | None:
        if config.get("filter"):
            return None
        try:
            body = self._request(client, "POST", f"/{self._index(target)}/_count")
            return int(body["count"])
        except Exception:  # noqa: BLE001
            return None

    def describe_table(
        self, *, config: dict[str, Any], secret_value: str | None, table: str
    ) -> list[dict[str, Any]]:
        client = self._open(config, secret_value)
        try:
            body = self._request(client, "GET", f"/{self._index(table)}/_mapping")
        finally:
            self._close(client)
        cols: dict[str, str] = {}
        for entry in body.values():
            props = (entry.get("mappings") or {}).get("properties") or {}
            for name, typ in flatten_mapping(props):
                cols.setdefault(name, typ)
        return [{"name": n, "dtype": t, "nullable": True, "sample": None} for n, t in cols.items()]

    def _documents(
        self,
        client: Any,
        config: dict[str, Any],
        *,
        target: str,
        limit: int,
        increment: Increment | None,
    ) -> Iterator[Mapping[str, Any]]:
        index = self._index(target)
        body: dict[str, Any] = {
            "query": build_query(config, increment),
            "size": min(_PAGE, int(limit)),
            "sort": ["_doc"],
        }
        projection = common.projection_list(config.get("projection"))
        if projection:
            body["_source"] = projection
        page = self._request(
            client, "POST", f"/{index}/_search", params={"scroll": _SCROLL}, json=body
        )
        sent = 0
        while True:
            hits = (page.get("hits") or {}).get("hits") or []
            if not hits:
                return
            for hit in hits:
                doc = dict(hit.get("_source") or {})
                doc["_id"] = hit.get("_id")
                yield doc
                sent += 1
                if sent >= limit:
                    return
            sid = page.get("_scroll_id")
            if not sid:
                return
            page = self._request(
                client, "POST", "/_search/scroll", json={"scroll": _SCROLL, "scroll_id": sid}
            )


class OpenSearchDriver(ElasticsearchDriver):
    kind = "opensearch"
    token_scheme = "Bearer"


__all__ = ["ElasticsearchDriver", "OpenSearchDriver", "build_query", "flatten_mapping"]
