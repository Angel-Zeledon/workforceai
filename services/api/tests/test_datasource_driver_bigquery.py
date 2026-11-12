"""BigQuery driver tests.

BigQuery doesn't go through SQLAlchemy — the client library owns the
whole query -> DataFrame path. ``_client()`` is factored out precisely
so tests can monkeypatch it with a fake client returning canned data,
independent of whether ``google-cloud-bigquery`` is installed (it
happens to be, via the new `bigquery` extra, but these tests don't rely
on that — they never construct a real client). This verifies the driver
builds the right table reference / query and shapes the DataFrame
correctly; it does NOT verify against a real BigQuery project (needs
real cloud credentials, which this repo's tests never use).
"""

from __future__ import annotations

import json

import pandas as pd
import pytest

from pycaret_server.datasources import bigquery_driver
from pycaret_server.datasources.base import DatasourceDriverError
from pycaret_server.datasources.bigquery_driver import (
    BigQueryDriver,
    _resolve_query,
    _table_ref,
)


def test_table_ref_builds_fully_qualified_name():
    ref = _table_ref({"project_id": "proj", "dataset": "ds", "table": "orders"})
    assert ref == "`proj.ds.orders`"


def test_table_ref_requires_all_three_fields():
    try:
        _table_ref({"project_id": "proj", "dataset": "ds"})
        raise AssertionError("expected DatasourceDriverError")
    except DatasourceDriverError:
        pass


def test_resolve_query_prefers_explicit_query():
    assert _resolve_query({"query": "SELECT 1"}) == "SELECT 1"


def test_resolve_query_builds_select_star():
    q = _resolve_query({"project_id": "proj", "dataset": "ds", "table": "orders"})
    assert q == "SELECT * FROM `proj.ds.orders`"


class _FakeQueryJob:
    statement_type = "SELECT"

    def __init__(self, df: pd.DataFrame):
        self._df = df

    def to_dataframe(self):
        return self._df

    def result(self, timeout=None):  # noqa: ARG002
        return self


class _FakeDataset:
    def __init__(self, dataset_id: str):
        self.dataset_id = dataset_id


class _FakeTable:
    def __init__(self, table_id: str):
        self.table_id = table_id


class _FakeClient:
    def __init__(self, *, query_responses: dict[str, pd.DataFrame], datasets=None, tables=None):
        self._query_responses = query_responses
        self._datasets = datasets or []
        self._tables = tables or {}
        self.queries: list[str] = []
        self.configs: list[dict] = []

    def query(self, sql: str, job_config=None):
        self.configs.append(dict(job_config or {}))
        if (job_config or {}).get("dry_run"):
            return _FakeQueryJob(pd.DataFrame())
        self.queries.append(sql)
        for key, df in self._query_responses.items():
            if key in sql:
                return _FakeQueryJob(df)
        raise AssertionError(f"unexpected query: {sql}")

    def list_datasets(self, project_id=None):  # noqa: ARG002
        return [_FakeDataset(d) for d in self._datasets]

    def list_tables(self, ref):
        return [_FakeTable(t) for t in self._tables.get(ref, [])]


@pytest.fixture
def fake_client(monkeypatch):
    df = pd.DataFrame({"id": [1, 2, 3], "name": ["a", "b", "c"]})
    count_df = pd.DataFrame({"c": [3]})
    client = _FakeClient(
        query_responses={"COUNT(*)": count_df, "orders": df},
        datasets=["ds1"],
        tables={"proj.ds1": ["orders", "customers"]},
    )
    monkeypatch.setattr(bigquery_driver, "_client", lambda config, secret: client)
    monkeypatch.setattr(bigquery_driver, "_job_config", lambda **kw: kw)
    return client


def test_read_full_runs_the_resolved_query(fake_client):
    driver = BigQueryDriver()
    df = driver.read_full(
        config={"project_id": "proj", "dataset": "ds1", "table": "orders"},
        secret_value=None,
    )
    assert list(df.columns) == ["id", "name"]
    assert len(df) == 3
    assert fake_client.queries == ["SELECT * FROM `proj.ds1.orders`"]
    # Table mode takes the guarded path: dry run first, bytes cap on both jobs.
    assert [c.get("dry_run", False) for c in fake_client.configs] == [True, False]
    assert all(c["maximum_bytes_billed"] > 0 for c in fake_client.configs)


def test_table_mode_introspect_is_dry_run_checked_and_capped(fake_client):
    BigQueryDriver().introspect(
        config={"project_id": "proj", "dataset": "ds1", "table": "orders"},
        secret_value=None,
        sample_rows=2,
    )
    assert [c.get("dry_run", False) for c in fake_client.configs] == [True, False, True, False]
    assert all(c["maximum_bytes_billed"] > 0 for c in fake_client.configs)
    assert all("_pc_src" in q for q in fake_client.queries)


def test_table_mode_rejects_a_non_select_dry_run(monkeypatch):
    from pycaret_server.datasources.sql_guard import QueryRejectedError

    class _ScriptJob(_FakeQueryJob):
        statement_type = "SCRIPT"

    class _ScriptClient(_FakeClient):
        def query(self, sql, job_config=None):
            self.configs.append(dict(job_config or {}))
            return _ScriptJob(pd.DataFrame())

    client = _ScriptClient(query_responses={})
    monkeypatch.setattr(bigquery_driver, "_client", lambda config, secret: client)
    monkeypatch.setattr(bigquery_driver, "_job_config", lambda **kw: kw)
    with pytest.raises(QueryRejectedError):
        BigQueryDriver().read_full(
            config={"project_id": "proj", "dataset": "ds1", "table": "orders"},
            secret_value=None,
        )
    assert len(client.configs) == 1 and client.configs[0]["dry_run"] is True


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("table", "t`; DROP TABLE `p.d.x"),
        ("table", "t`"),
        ("table", "t.x"),
        ("table", "t'x"),
        ("table", 't"x'),
        ("table", "t;x"),
        ("table", "t\\x"),
        ("table", "t\x00x"),
        ("table", "t\nx"),
        ("table", "   "),
        ("table", "x" * 1025),
        ("dataset", "d`; DROP TABLE `p.d.x"),
        ("dataset", "d.x"),
        ("dataset", "d-x"),
        ("dataset", "d x"),
        ("project_id", "p`; DROP TABLE `p.d.x"),
        ("project_id", "Proj"),
        ("project_id", "p.d"),
        ("project_id", "p x"),
    ],
)
def test_table_ref_rejects_identifiers_that_could_break_out(field, value):
    cfg = {"project_id": "proj", "dataset": "ds", "table": "orders", field: value}
    with pytest.raises(DatasourceDriverError):
        _table_ref(cfg)


@pytest.mark.parametrize(
    ("project", "dataset", "table"),
    [
        ("my-project-123", "sales_2024", "orders"),
        ("example.com:my-project", "ds", "orders"),
        ("proj", "ds", "Ventas Año"),
        ("proj", "ds", "daily-orders 2024"),
        ("proj", "ds", "表_1"),
    ],
)
def test_table_ref_accepts_valid_bigquery_names(project, dataset, table):
    ref = _table_ref({"project_id": project, "dataset": dataset, "table": table})
    assert ref == f"`{project}.{dataset}.{table}`"


def test_list_tables_validates_project_and_dataset(fake_client):
    with pytest.raises(DatasourceDriverError):
        BigQueryDriver().list_tables(
            config={"project_id": "proj", "dataset": "ds1/../x"}, secret_value=None
        )


def test_introspect_shapes_schema_description(fake_client):
    driver = BigQueryDriver()
    schema = driver.introspect(
        config={"project_id": "proj", "dataset": "ds1", "table": "orders"},
        secret_value=None,
        sample_rows=2,
    )
    assert schema.row_count == 3
    assert {c["name"] for c in schema.columns} == {"id", "name"}
    assert len(schema.sample_rows) == 3  # fake client ignores LIMIT, returns full df


def test_list_tables_scoped_to_one_dataset(fake_client):
    driver = BigQueryDriver()
    tables = driver.list_tables(config={"project_id": "proj", "dataset": "ds1"}, secret_value=None)
    assert tables == ["ds1.orders", "ds1.customers"]


def test_list_tables_across_all_datasets_when_none_given(monkeypatch):
    client = _FakeClient(
        query_responses={},
        datasets=["ds1", "ds2"],
        tables={"proj.ds1": ["orders"], "proj.ds2": ["events"]},
    )
    monkeypatch.setattr(bigquery_driver, "_client", lambda config, secret: client)

    driver = BigQueryDriver()
    tables = driver.list_tables(config={"project_id": "proj"}, secret_value=None)
    assert tables == ["ds1.orders", "ds2.events"]


def test_client_uses_service_account_json_from_secret(monkeypatch):
    """Real-package test (skips if `google-cloud-bigquery` isn't installed):
    monkeypatches the actual client classes rather than faking `_client()`
    itself, to prove the driver wires the secret's JSON into
    `Credentials.from_service_account_info` and passes `project_id`
    through -- the one bit of auth-wiring logic worth verifying beyond
    the fake-`_client` tests above."""
    bigquery = pytest.importorskip("google.cloud.bigquery")
    service_account = pytest.importorskip("google.oauth2.service_account")

    captured = {}

    def _fake_from_service_account_info(info):
        captured["info"] = info
        return "fake-creds"

    class _FakeBigQueryClient:
        def __init__(self, *, project, credentials):
            captured["project"] = project
            captured["credentials"] = credentials

    monkeypatch.setattr(
        service_account.Credentials,
        "from_service_account_info",
        staticmethod(_fake_from_service_account_info),
    )
    monkeypatch.setattr(bigquery, "Client", _FakeBigQueryClient)

    key_json = json.dumps({"project_id": "from-key", "client_email": "x@y.iam"})
    bigquery_driver._client({"project_id": "proj"}, key_json)

    assert captured["info"]["client_email"] == "x@y.iam"
    assert captured["project"] == "proj"
    assert captured["credentials"] == "fake-creds"


def test_client_rejects_non_json_secret():
    # `_client()` imports `google.cloud.bigquery` before it validates the
    # secret, so this needs the `bigquery` extra to reach the assertion.
    pytest.importorskip("google.cloud.bigquery")

    with pytest.raises(DatasourceDriverError):
        bigquery_driver._client({"project_id": "proj"}, "not-json")
