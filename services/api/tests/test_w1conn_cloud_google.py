"""Google connectors with fakes: Sheets (httpx MockTransport), Spanner, Firestore, Bigtable, Cloud SQL."""

from __future__ import annotations

import json
from typing import Any

import pytest

from pycaret_server.connectors.cloud import google as g
from pycaret_server.datasources.object_errors import IntegrationError
from pycaret_server.datasources.sql_guard import InvalidNameError

SID = "1AbCdEfGhIjKlMnOpQrStUvWxYz0123456789_-"


# ------------------------------------------------------------------- Sheets


def test_spreadsheet_id_from_urls_and_ids() -> None:
    assert g.spreadsheet_id(f"https://docs.google.com/spreadsheets/d/{SID}/edit#gid=0") == SID
    assert g.spreadsheet_id(SID) == SID
    with pytest.raises(InvalidNameError):
        g.spreadsheet_id("not a sheet!")


def _sheets(monkeypatch, handler):
    import httpx

    seen: list[httpx.Request] = []

    def respond(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return handler(request)

    monkeypatch.setattr(g, "_http_client", lambda: httpx.Client(transport=httpx.MockTransport(respond)))
    drv = g.GoogleSheetsDriver()
    monkeypatch.setattr(drv, "_token", lambda secret, config: "tok")
    return drv, seen


def test_sheets_lists_tabs_and_reads_with_header(monkeypatch) -> None:
    import httpx

    def handler(req: httpx.Request) -> httpx.Response:
        assert req.headers["authorization"] == "Bearer tok"
        if "/values/" in req.url.path:
            return httpx.Response(200, json={"values": [["id", "name", ""], ["1", "a"], ["2", "b", "x"]]})
        return httpx.Response(200, json={"sheets": [{"properties": {"title": "Data"}}, {"properties": {"title": "It's"}}]})

    drv, seen = _sheets(monkeypatch, handler)
    cfg = {"spreadsheet": f"https://docs.google.com/spreadsheets/d/{SID}/edit"}
    assert drv.list_tables(config=cfg, secret_value="{}") == ["Data", "It's"]
    df = drv.read_full(config={**cfg, "table": "It's"}, secret_value="{}")
    assert list(df.columns) == ["id", "name", "column_3"] and len(df) == 2
    assert "%27It%27%27s%27%21A1%3AZZ" in str(seen[-1].url)


def test_sheets_not_shared_is_coded(monkeypatch) -> None:
    import httpx

    drv, _ = _sheets(monkeypatch, lambda r: httpx.Response(404, json={"error": {}}))
    with pytest.raises(IntegrationError) as err:
        drv.check_connection(config={"spreadsheet": SID}, secret_value="{}")
    assert err.value.code == "sheet_not_shared"


def test_sheets_api_disabled_and_quota(monkeypatch) -> None:
    import httpx

    drv, _ = _sheets(monkeypatch, lambda r: httpx.Response(403, text="SERVICE_DISABLED"))
    with pytest.raises(IntegrationError) as err:
        drv.check_connection(config={"spreadsheet": SID}, secret_value="{}")
    assert err.value.code == "api_not_enabled"
    drv, _ = _sheets(monkeypatch, lambda r: httpx.Response(429, text="slow down"))
    with pytest.raises(IntegrationError) as err:
        drv.check_connection(config={"spreadsheet": SID}, secret_value="{}")
    assert err.value.code == "quota_exceeded"


def test_sheets_row_cap_header_row_and_range(monkeypatch) -> None:
    import httpx

    from pycaret_server.datasources.sql_guard import RowCapExceededError

    rows = [["h"]] + [[str(i)] for i in range(5)]
    drv, seen = _sheets(monkeypatch, lambda r: httpx.Response(200, json={"values": rows}))
    with pytest.raises(RowCapExceededError):
        drv.read_full(config={"spreadsheet": SID, "table": "S", "_row_cap": 3}, secret_value="{}")
    df = drv.read_full(config={"spreadsheet": SID, "table": "S", "limit": 2, "header_row": 3}, secret_value="{}")
    assert len(df) == 2 and "A3%3AZZ" in str(seen[-1].url)
    with pytest.raises(InvalidNameError):
        drv.read_full(config={"spreadsheet": SID, "table": "S", "cell_range": "A1;DROP"}, secret_value="{}")


def test_sheets_preview_row_count(monkeypatch) -> None:
    import httpx

    drv, _ = _sheets(monkeypatch, lambda r: httpx.Response(200, json={"values": [["a"], ["1"], ["2"]]}))
    desc = drv.introspect(config={"spreadsheet": SID, "table": "S"}, secret_value="{}", sample_rows=20)
    assert desc.row_count == 2 and desc.columns[0]["name"] == "a"


# ------------------------------------------------------------------ Spanner


class _Field:
    def __init__(self, name: str) -> None:
        self.name = name


class _Results(list):
    fields = [_Field("a"), _Field("b")]


class _Snap:
    def __init__(self, log: list[str]) -> None:
        self.log = log

    def __enter__(self) -> _Snap:
        return self

    def __exit__(self, *a: Any) -> None:
        return None

    def execute_sql(self, sql: str, timeout: Any = None) -> _Results:
        self.log.append(sql)
        return _Results([[1, "x"], [2, "y"]])


class _SpDb:
    def __init__(self) -> None:
        self.log: list[str] = []

    def snapshot(self) -> _Snap:
        return _Snap(self.log)


def test_spanner_limits_and_reads_through_a_snapshot(monkeypatch) -> None:
    db = _SpDb()
    drv = g.SpannerDriver()
    monkeypatch.setattr(drv, "_connect", lambda config, secret: g._SpannerConn(db, object()))
    df = drv.read_full(config={"table": "Orders"}, secret_value=None)
    assert list(df.columns) == ["a", "b"] and len(df) == 2
    assert db.log[0].startswith("SELECT * FROM (SELECT * FROM `Orders`) AS _pc_src LIMIT ")


def test_spanner_rejects_writes() -> None:
    from pycaret_server.datasources import sql_guard

    with pytest.raises(sql_guard.QueryRejectedError):
        sql_guard.validate_readonly_query("DELETE FROM t WHERE true", dialect="spanner")
    assert sql_guard.validate_readonly_query("SELECT 1", dialect="spanner") == "SELECT 1"


def test_spanner_incremental_wraps_the_query(monkeypatch) -> None:
    db = _SpDb()
    drv = g.SpannerDriver()
    monkeypatch.setattr(drv, "_connect", lambda config, secret: g._SpannerConn(db, object()))
    drv.read_full(config={"table": "T", "_increment": {"key": "id", "after": 9}}, secret_value=None)
    assert "WHERE `id` > 9" in db.log[0]


# ---------------------------------------------------------------- Firestore


def test_firestore_filters_are_validated() -> None:
    assert g._firestore_filters('[{"field":"a","op":"==","value":1}]') == [{"field": "a", "op": "==", "value": 1}]
    assert g._firestore_filters(None) == []
    for bad in ('{"a": 1}', '[{"field":"a","op":"$where","value":1}]', '[{"op":"==","value":1}]'):
        with pytest.raises(IntegrationError) as err:
            g._firestore_filters(bad)
        assert err.value.code == "invalid_filter"


def test_firestore_documents(monkeypatch) -> None:
    pytest.importorskip("google.cloud.firestore")

    class _Doc:
        def __init__(self, i: int) -> None:
            self.id, self._d = f"d{i}", {"n": i, "m": {"k": i}}

        def to_dict(self) -> dict:
            return self._d

    class _Q:
        def __init__(self) -> None:
            self.wheres: list[Any] = []
            self.n = None

        def where(self, filter: Any) -> _Q:  # noqa: A002
            self.wheres.append(filter)
            return self

        def limit(self, n: int) -> _Q:
            self.n = n
            return self

        def stream(self, timeout: Any = None):
            return iter([_Doc(1), _Doc(2)])

    q = _Q()

    class _Client:
        def collection(self, name: str) -> _Q:
            return q

        def collections(self):
            return []

    drv = g.FirestoreDriver()
    monkeypatch.setattr(drv, "_connect", lambda c, s: _Client())
    df = drv.read_full(
        config={"collection": "orders", "filter": '[{"field":"s","op":"==","value":"x"}]',
                "_increment": {"key": "n", "after": 0}},
        secret_value=None,
    )
    assert list(df["_id"]) == ["d1", "d2"] and "m.k" in df.columns and len(q.wheres) == 2


def test_firestore_collection_path_is_checked(monkeypatch) -> None:
    pytest.importorskip("google.cloud.firestore")
    drv = g.FirestoreDriver()
    monkeypatch.setattr(drv, "_connect", lambda c, s: object())
    with pytest.raises(InvalidNameError):
        drv.read_full(config={"collection": "a/b"}, secret_value=None)


# ----------------------------------------------------------------- Bigtable


def test_bigtable_prefix_end() -> None:
    assert g._prefix_end(b"user#") == b"user$"
    assert g._prefix_end(b"a\xff") == b"b"
    assert g._prefix_end(b"\xff") is None


def test_bigtable_rows_latest_cell(monkeypatch) -> None:
    pytest.importorskip("google.cloud.bigtable")

    class _Cell:
        def __init__(self, v: bytes) -> None:
            self.value = v

    class _Row:
        row_key = b"k1"
        cells = {"cf": {b"q": [_Cell(b"new"), _Cell(b"old")]}}

    class _Table:
        kw: dict = {}

        def read_rows(self, **kw: Any):
            _Table.kw = kw
            return iter([_Row()])

    class _Inst:
        def table(self, name: str) -> _Table:
            return _Table()

        def list_tables(self):
            return []

    drv = g.BigtableDriver()
    monkeypatch.setattr(drv, "_connect", lambda c, s: _Inst())
    df = drv.read_full(config={"table_id": "t1", "row_prefix": "user#"}, secret_value=None)
    assert df.iloc[0]["cf:q"] == "new" and df.iloc[0]["_row_key"] == "k1"
    assert _Table.kw["start_key"] == b"user#" and _Table.kw["end_key"] == b"user$"


# ------------------------------------------------------------------ Cloud SQL


def test_cloudsql_ip_mode_uses_the_inherited_url() -> None:
    drv = g.CloudSqlPostgresDriver()
    url = drv._url({"host": "10.0.0.5", "database": "d", "user": "u"}, "pw")
    assert url.host == "10.0.0.5" and url.password == "pw"


def test_cloudsql_connector_mode_delegates(monkeypatch) -> None:
    drv = g.CloudSqlMySQLDriver()
    seen: dict[str, Any] = {}

    class _Fake:
        def check_connection(self, *, config, secret_value):
            seen.update(config=config, secret=secret_value)

    monkeypatch.setattr(drv, "_conn_sql", lambda: _Fake())
    drv.check_connection(config={"mode": "connector", "database": "d"}, secret_value="dbpw")
    assert seen["config"]["_db_password"] == "dbpw" and seen["secret"] is None
    drv.check_connection(config={"mode": "connector"}, secret_value=json.dumps({"type": "service_account"}))
    assert seen["secret"] is not None


def test_cloudsql_instance_name_is_validated() -> None:
    with pytest.raises(InvalidNameError):
        g.CloudSqlConnectorSql("postgres")._connect({"instance_connection_name": "bad name"}, None)


def test_cloudsql_connector_quotes_per_engine() -> None:
    assert g.CloudSqlConnectorSql("mysql")._quote("t") == "`t`"
    assert g.CloudSqlConnectorSql("sqlserver")._quote("t") == "[t]"
    assert g.CloudSqlConnectorSql("postgres")._quote("t") == '"t"'
    with pytest.raises(InvalidNameError):
        g.CloudSqlConnectorSql("mysql")._quote("a`b")
