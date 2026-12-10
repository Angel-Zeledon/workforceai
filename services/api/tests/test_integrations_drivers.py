"""Fake-backed tests: Snowflake key pair, BigQuery paging, hub token drivers, run import."""

from __future__ import annotations

import pytest

pd = pytest.importorskip("pandas")


def _rsa_pem(password: bytes | None = None) -> str:
    rsa = pytest.importorskip("cryptography.hazmat.primitives.asymmetric.rsa")
    from cryptography.hazmat.primitives import serialization

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    enc = serialization.BestAvailableEncryption(password) if password else serialization.NoEncryption()
    return key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, enc
    ).decode()


def test_snowflake_key_pair_plain_and_json_with_passphrase():
    from pycaret_server.datasources.snowflake_driver import parse_key_pair

    assert parse_key_pair("hunter2") is None  # a password
    der, _ = parse_key_pair(_rsa_pem())
    assert isinstance(der, bytes) and len(der) > 500
    import json

    secret = json.dumps({"private_key": _rsa_pem(b"pw"), "passphrase": "pw"})
    assert parse_key_pair(secret)[0]


def test_snowflake_bad_key_is_a_clear_error():
    from pycaret_server.datasources.base import DatasourceDriverError
    from pycaret_server.datasources.snowflake_driver import parse_key_pair

    with pytest.raises(DatasourceDriverError):
        parse_key_pair("-----BEGIN PRIVATE KEY-----\nnot a key\n-----END PRIVATE KEY-----")


class _Cur:
    def __init__(self, parts):
        self._parts = parts
        self.pulled = 0

    def fetch_pandas_batches(self):
        for p in self._parts:
            self.pulled += 1
            yield p


def test_snowflake_fetch_stops_at_cap():
    from pycaret_server.datasources.snowflake_driver import _fetch_frame

    parts = [pd.DataFrame({"a": range(100)}) for _ in range(10)]
    cur = _Cur(parts)
    df = _fetch_frame(cur, cap=150)
    assert cur.pulled == 2 and len(df) == 200


class _Result:
    def __init__(self, parts):
        self._parts = parts
        self.pulled = 0

    def to_dataframe_iterable(self):
        for p in self._parts:
            self.pulled += 1
            yield p

    def to_dataframe(self):
        return pd.concat(self._parts)


def test_bigquery_pages_stop_at_cap():
    from pycaret_server.datasources.bigquery_driver import _frame_from_result

    res = _Result([pd.DataFrame({"a": range(100)}) for _ in range(10)])
    assert len(_frame_from_result(res, 150)) == 200 and res.pulled == 2


def test_hub_driver_requires_token_and_lists_nothing():
    from pycaret_server.datasources.hub_drivers import HuggingFaceDriver
    from pycaret_server.datasources.object_errors import IntegrationError

    drv = HuggingFaceDriver()
    assert drv.list_tables(config={}, secret_value="t") == []
    with pytest.raises(IntegrationError):
        drv.check_connection(config={}, secret_value="")


def test_hub_driver_maps_rejected_token(monkeypatch):
    from pycaret_server.datasources.hub_drivers import HuggingFaceDriver
    from pycaret_server.datasources.object_errors import IntegrationError
    from pycaret_server.interop import huggingface as hf
    from pycaret_server.interop.errors import InteropError

    def boom(token):
        raise InteropError("hf_token_invalid", "bad", status=401)

    monkeypatch.setattr(hf, "whoami", boom)
    with pytest.raises(IntegrationError) as e:
        HuggingFaceDriver().check_connection(config={}, secret_value="tok")
    assert e.value.code == "auth_failed"


def test_wandb_to_external_maps_history_and_summary():
    from pycaret_server.interop import wandb_source

    class Run:
        id = "abc"
        name = "r1"
        state = "finished"
        created_at = "2026-01-01T00:00:00Z"
        config = {"lr": 0.1, "_wandb": {}}
        tags = ["t"]
        summary = type("S", (), {"_json_dict": {"acc": 0.9, "_runtime": 10}})()
        url = "https://wandb.example/r"

        def scan_history(self, page_size=1000):
            yield {"_step": 0, "_timestamp": 1.0, "loss": 1.0}
            yield {"_step": 1, "_timestamp": 2.0, "loss": 0.5}

        def logged_artifacts(self):
            return []

    ext = wandb_source.to_external(Run(), max_points=100)
    assert ext.external_id == "abc" and ext.params == {"lr": 0.1}
    assert [m["value"] for m in ext.metrics] == [1.0, 0.5]
    assert ext.summary == {"acc": 0.9} and ext.ended_ms == ext.started_ms + 10_000
