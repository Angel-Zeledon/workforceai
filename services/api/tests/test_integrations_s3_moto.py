"""Bucket driver against a moto-mocked S3 (no network)."""

from __future__ import annotations

import io

import pytest

boto3 = pytest.importorskip("boto3")
moto = pytest.importorskip("moto")
pd = pytest.importorskip("pandas")

from pycaret_server.datasources import object_backends as ob  # noqa: E402
from pycaret_server.datasources.object_driver import (  # noqa: E402
    ObjectStorageDriver,
    WriteDisabledError,
    WritePathError,
)

CFG = {"bucket": "demo", "region": "us-east-1"}


@pytest.fixture
def s3(monkeypatch):
    with moto.mock_aws():
        client = boto3.client("s3", region_name="us-east-1")
        client.create_bucket(Bucket="demo")
        monkeypatch.setattr(ob, "_s3_client", lambda config, secret: client)
        yield client


def _put_csv(client, key, df):
    client.put_object(Bucket="demo", Key=key, Body=df.to_csv(index=False).encode())


def test_browse_lists_prefixes_and_objects(s3):
    _put_csv(s3, "data/a.csv", pd.DataFrame({"x": [1]}))
    _put_csv(s3, "data/sub/b.csv", pd.DataFrame({"x": [2]}))
    out = ObjectStorageDriver().browse(config=CFG, secret_value=None, path="data/", cursor=None, limit=50)
    assert [p["name"] for p in out["prefixes"]] == ["sub"]
    assert [o["name"] for o in out["objects"]] == ["a.csv"]


def test_read_single_csv(s3):
    _put_csv(s3, "t.csv", pd.DataFrame({"x": [1, 2], "y": ["a", "b"]}))
    df = ObjectStorageDriver().read_full(config={**CFG, "target_path": "t.csv"}, secret_value=None)
    assert list(df.columns) == ["x", "y"] and len(df) == 2


def test_read_partitioned_folder(s3):
    for year in (2025, 2026):
        _put_csv(s3, f"part/year={year}/f.csv", pd.DataFrame({"v": [year]}))
    df = ObjectStorageDriver().read_full(
        config={**CFG, "target_path": "part/", "format": "csv", "hive_partitioning": True}, secret_value=None
    )
    assert len(df) == 2
    assert "year" in df.columns


def test_read_parquet(s3):
    pytest.importorskip("pyarrow")
    buf = io.BytesIO()
    pd.DataFrame({"a": [1, 2, 3]}).to_parquet(buf)
    s3.put_object(Bucket="demo", Key="p.parquet", Body=buf.getvalue())
    df = ObjectStorageDriver().read_full(config={**CFG, "target_path": "p.parquet"}, secret_value=None)
    assert df["a"].tolist() == [1, 2, 3]


def test_write_requires_opt_in_and_prefix(s3):
    drv = ObjectStorageDriver()
    with pytest.raises(WriteDisabledError):
        drv.write_object(config=CFG, secret_value=None, key="out/x.csv", data=b"a", content_type="text/csv")
    cfg = {**CFG, "allow_write": True, "write_prefix": "out/"}
    with pytest.raises(WritePathError):
        drv.write_object(config=cfg, secret_value=None, key="other/x.csv", data=b"a", content_type="text/csv")
    key = drv.write_object(config=cfg, secret_value=None, key="out/x.csv", data=b"a,b\n", content_type="text/csv")
    assert s3.get_object(Bucket="demo", Key=key)["Body"].read() == b"a,b\n"


def test_missing_bucket_is_a_coded_failure(s3):
    from pycaret_server.datasources.connect_errors import classify_connect_error

    with pytest.raises(Exception) as exc:
        ObjectStorageDriver().check_connection(config={**CFG, "bucket": "nope"}, secret_value=None)
    assert classify_connect_error(exc.value).code in {"bucket_not_found", "permission_denied", "unknown"}
