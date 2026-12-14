"""AWS connectors with fakes: RDS IAM tokens, Athena, DynamoDB, Redshift IAM."""

from __future__ import annotations

import sys
import types
from typing import Any

import pytest

from pycaret_server.connectors.cloud import aws, creds
from pycaret_server.datasources.sql_guard import InvalidNameError


class _Rds:
    def generate_db_auth_token(self, **kw: Any) -> str:
        self.kw = kw
        return "IAM-TOKEN"


class _Session:
    def __init__(self) -> None:
        self.rds = _Rds()

    def client(self, name: str, **_: Any) -> Any:
        assert name == "rds"
        return self.rds


def _cfg(**extra: Any) -> dict[str, Any]:
    return {"host": "db.example.com", "database": "app", "user": "iam_user", "region": "us-east-1", **extra}


def test_rds_postgres_iam_token_is_the_password_and_tls_is_required(monkeypatch) -> None:
    sess = _Session()
    monkeypatch.setattr(creds, "aws_session", lambda *a, **k: sess)
    url = aws.RdsPostgresDriver()._url(_cfg(iam_auth=True), None)
    assert url.password == "IAM-TOKEN"
    assert url.query.get("sslmode") == "require"
    assert sess.rds.kw["DBUsername"] == "iam_user" and sess.rds.kw["Port"] == 5432


def test_rds_mysql_iam_token_requires_tls(monkeypatch) -> None:
    monkeypatch.setattr(creds, "aws_session", lambda *a, **k: _Session())
    url = aws.RdsMySQLDriver()._url(_cfg(iam_auth="true"), None)
    assert url.password == "IAM-TOKEN" and url.query.get("ssl_check_hostname") == "false"


def test_rds_password_mode_does_not_call_aws(monkeypatch) -> None:
    def boom(*a: Any, **k: Any) -> Any:
        raise AssertionError("no AWS call without iam_auth")

    monkeypatch.setattr(creds, "aws_session", boom)
    url = aws.RdsPostgresDriver()._url(_cfg(), "pw")
    assert url.password == "pw"


def test_region_is_validated() -> None:
    with pytest.raises(InvalidNameError):
        creds.checked_region({"region": "us-east-1; drop"})


def test_athena_connect_arguments(monkeypatch) -> None:
    seen: dict[str, Any] = {}
    fake = types.ModuleType("pyathena")
    fake.connect = lambda **kw: seen.update(kw) or object()  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "pyathena", fake)
    monkeypatch.setattr(
        creds, "aws_credentials_kwargs", lambda *a, **k: {"aws_access_key_id": "AK", "aws_secret_access_key": "SK"}
    )
    aws.AthenaDriver()._connect(
        {"region": "eu-west-1", "s3_staging_dir": "s3://bkt/out/", "schema": "sales"}, "secret"
    )
    assert seen["region_name"] == "eu-west-1" and seen["schema_name"] == "sales"
    assert seen["s3_staging_dir"] == "s3://bkt/out/" and seen["result_reuse_enable"] is True


def test_athena_rejects_a_bad_staging_location(monkeypatch) -> None:
    monkeypatch.setitem(sys.modules, "pyathena", types.ModuleType("pyathena"))
    with pytest.raises(InvalidNameError):
        aws.AthenaDriver()._connect({"region": "us-east-1", "s3_staging_dir": "http://evil/"}, None)


def test_athena_dialect_is_guarded() -> None:
    from pycaret_server.datasources import sql_guard

    q = sql_guard.validate_readonly_query("SELECT a FROM t", dialect="athena")
    assert sql_guard.limited_select("athena", q, 5).endswith("LIMIT 5")
    with pytest.raises(sql_guard.QueryRejectedError):
        sql_guard.validate_readonly_query("SELECT * FROM TABLE(x())", dialect="athena")


class _Table:
    def __init__(self, pages: list[list[dict]]) -> None:
        self.pages, self.calls = pages, []
        self.item_count = 3

    def scan(self, **kw: Any) -> dict[str, Any]:
        self.calls.append(kw)
        i = len(self.calls) - 1
        out: dict[str, Any] = {"Items": self.pages[i]}
        if i + 1 < len(self.pages):
            out["LastEvaluatedKey"] = {"id": i}
        return out


class _Resource:
    def __init__(self, table: _Table) -> None:
        self.table = table

    def Table(self, name: str) -> _Table:  # noqa: N802
        return self.table


def _dynamo(monkeypatch, pages) -> tuple[aws.DynamoDBDriver, _Table]:
    table = _Table(pages)
    drv = aws.DynamoDBDriver()
    monkeypatch.setattr(drv, "_connect", lambda config, secret: _Resource(table))
    return drv, table


def test_dynamodb_pages_flattens_and_projects(monkeypatch) -> None:
    from decimal import Decimal

    drv, table = _dynamo(monkeypatch, [[{"id": 1, "n": Decimal("2.5"), "a": {"b": 1}}], [{"id": 2}]])
    df = drv.read_full(config={"table": "t", "projection": "id, n"}, secret_value=None)
    assert len(df) == 2 and "a.b" in df.columns and float(df["n"].iloc[0]) == 2.5
    assert table.calls[0]["ProjectionExpression"] == "#p0, #p1"
    assert table.calls[1]["ExclusiveStartKey"] == {"id": 0}


def test_dynamodb_row_cap(monkeypatch) -> None:
    from pycaret_server.datasources.sql_guard import RowCapExceededError

    drv, _ = _dynamo(monkeypatch, [[{"id": i} for i in range(5)]])
    with pytest.raises(RowCapExceededError):
        drv.read_full(config={"table": "t", "_row_cap": 3}, secret_value=None)


def test_dynamodb_user_limit_truncates(monkeypatch) -> None:
    drv, _ = _dynamo(monkeypatch, [[{"id": i} for i in range(5)]])
    assert len(drv.read_full(config={"table": "t", "limit": 2}, secret_value=None)) == 2


def test_dynamodb_incremental_filter(monkeypatch) -> None:
    pytest.importorskip("boto3")
    drv, table = _dynamo(monkeypatch, [[{"id": 9}]])
    drv.read_full(
        config={"table": "t", "_increment": {"key": "id", "after": 5}}, secret_value=None
    )
    assert "FilterExpression" in table.calls[0]


def test_redshift_iam_cluster_credentials(monkeypatch) -> None:
    from pycaret_server.datasources.redshift_driver import RedshiftDriver

    class _Rs:
        def get_cluster_credentials(self, **kw: Any) -> dict[str, str]:
            assert kw["ClusterIdentifier"] == "c1" and kw["AutoCreate"] is False
            return {"DbUser": "IAM:bob", "DbPassword": "TMPPW"}

    class _S:
        def client(self, name: str) -> Any:
            assert name == "redshift"
            return _Rs()

    monkeypatch.setattr(creds, "aws_session", lambda *a, **k: _S())
    url = RedshiftDriver()._url(
        {"host": "c.example.com", "database": "dev", "iam_auth": True, "cluster_identifier": "c1",
         "db_user": "bob", "region": "us-east-1"},
        None,
    )
    assert url.username == "IAM:bob" and url.password == "TMPPW" and url.port == 5439
