"""Generic HTTP(S) JSON API datasource driver.

Backs ``Connection.kind == "http"`` (modeled since Phase 4, unimplemented
until now). Configurable GET (or any method) against a JSON API; the
response body is parsed into a DataFrame via a "records path" — a
minimal dot-separated JSONPath — that finds the array of record objects
inside an arbitrary response envelope (e.g. ``{"data": {"items": [...]}}``
with ``records_path="data.items"``).

``requests`` is not a *direct* dependency of ``pycaret-server`` today,
but it's transitively guaranteed: ``pycaret-server`` always depends on
``pycaret`` (the engine), which depends on ``requests>=2.32``. It's also
already imported directly at module scope elsewhere in this package
(``pycaret_server/webhooks.py``), so importing it here — lazily, inside
each method, per this codebase's optional-dependency convention — adds
no new install-time cost and matches existing precedent.

Auth: the secret (resolved from the linked ``Secret`` row, same as every
other driver) is placed in ``config['auth_header']`` (default
``"Authorization"``), either raw or with a ``config['auth_scheme']``
prefix (e.g. ``"Bearer"``). No secret linked ⇒ no auth header sent —
useful for public APIs.
"""

from __future__ import annotations

from typing import Any

from pycaret_server.datasources.base import (
    DatasourceDriver,
    DatasourceDriverError,
    SchemaDescription,
)


def _build_headers(config: dict[str, Any], secret_value: str | None) -> dict[str, str]:
    headers = dict(config.get("headers") or {})
    if secret_value:
        header_name = str(config.get("auth_header") or "Authorization")
        scheme = config.get("auth_scheme")
        headers[header_name] = f"{scheme} {secret_value}" if scheme else secret_value
    return headers


def _extract_records(data: Any, path: str | None) -> list[Any]:
    """Navigate a dot-separated path to the array of records.

    ``path=None`` (or empty) requires the response body itself to already
    be a JSON array. Each path segment must be a dict key; the final
    segment must resolve to a list. Anything else raises
    ``DatasourceDriverError`` with a message pointing at the offending
    segment, so a misconfigured ``records_path`` fails legibly instead of
    with a bare ``KeyError``/``TypeError``.
    """
    if not path:
        if isinstance(data, list):
            return data
        raise DatasourceDriverError(
            "HTTP response body is not a JSON array; set 'records_path' to "
            "the dotted key path where the array of records lives"
        )
    cur = data
    for part in path.split("."):
        if not isinstance(cur, dict):
            raise DatasourceDriverError(
                f"records_path segment {part!r} traverses a non-object value "
                f"(records_path={path!r})"
            )
        if part not in cur:
            raise DatasourceDriverError(
                f"records_path segment {part!r} not found in response (records_path={path!r})"
            )
        cur = cur[part]
    if not isinstance(cur, list):
        raise DatasourceDriverError(
            f"records_path={path!r} resolved to a {type(cur).__name__}, not a list"
        )
    return cur


class HttpApiDriver(DatasourceDriver):
    kind = "http"

    def _fetch(self, config: dict[str, Any], secret_value: str | None) -> Any:
        import requests

        url = config.get("url")
        if not url:
            raise DatasourceDriverError("http config missing 'url'")
        method = str(config.get("method") or "GET").upper()
        resp = requests.request(
            method,
            url,
            headers=_build_headers(config, secret_value),
            params=config.get("params") or None,
            timeout=config.get("timeout", 30),
        )
        resp.raise_for_status()
        return resp.json()

    def test_connection(
        self, *, config: dict[str, Any], secret_value: str | None
    ) -> tuple[bool, str | None]:
        try:
            self._fetch(config, secret_value)
            return True, None
        except Exception as exc:  # noqa: BLE001
            return False, f"{type(exc).__name__}: {exc}"

    def list_tables(
        self,
        *,
        config: dict[str, Any],
        secret_value: str | None,  # noqa: ARG002
    ) -> list[str]:
        # An HTTP endpoint is one logical "table" — the configured URL —
        # mirroring the CSV/Parquet drivers' single-item convention.
        return [str(config.get("name") or config.get("url") or "http")]

    def introspect(
        self,
        *,
        config: dict[str, Any],
        secret_value: str | None,
        sample_rows: int = 20,
    ) -> SchemaDescription:
        import pandas as pd

        from pycaret_server.datasources._sql_common import jsonable

        data = self._fetch(config, secret_value)
        records = _extract_records(data, config.get("records_path"))
        df = pd.json_normalize(records)
        columns = []
        for col in df.columns:
            s = df[col]
            sample = s.dropna().iloc[0] if s.dropna().shape[0] else None
            columns.append(
                {
                    "name": str(col),
                    "dtype": str(s.dtype),
                    "nullable": bool(s.isna().any()),
                    "sample": jsonable(sample),
                }
            )
        sample_df = df.head(sample_rows).to_dict(orient="records")
        return SchemaDescription(
            columns=columns,
            row_count=int(len(df)),
            byte_count=None,
            sample_rows=[{k: jsonable(v) for k, v in row.items()} for row in sample_df],
        )

    def read_full(
        self,
        *,
        config: dict[str, Any],
        secret_value: str | None,
    ) -> Any:
        import pandas as pd

        data = self._fetch(config, secret_value)
        records = _extract_records(data, config.get("records_path"))
        return pd.json_normalize(records)
