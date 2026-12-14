"""Dataset contract check: one test per violation kind, a clean frame, the endpoint."""

from __future__ import annotations

from datetime import UTC, datetime

import pandas as pd
import pytest
from test_data_doctor_api import client  # noqa: F401
from test_data_doctor_api import _setup

from pycaret_server.data_doctor.contract import check_contract

NOW = datetime(2026, 12, 1, 12, tzinfo=UTC)


def _df() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "id": [1, 2, 3],
            "price": [1.5, 2.0, 3.0],
            "kind": ["a", "b", "a"],
            "code": ["AB1", "CD2", "EF3"],
            "ts": ["2026-12-01 10:00", "2026-12-01 11:00", "2026-12-01 11:30"],
        }
    )


CONTRACT = {
    "columns": [
        {"name": "id", "dtype": "int", "nullable": False},
        {"name": "price", "dtype": "float", "min": 0, "max": 10},
        {"name": "kind", "dtype": "str", "allowed_values": ["a", "b"]},
        {"name": "code", "dtype": "str", "regex": "[A-Z]{2}[0-9]"},
        {"name": "ts", "dtype": "datetime"},
    ],
    "min_rows": 3,
    "max_age_hours": 24,
    "date_column": "ts",
}


def _codes(df, contract=CONTRACT):
    return {(v["code"], v["column"]): v for v in check_contract(df, contract, NOW)}


def test_clean_frame_has_no_violations() -> None:
    assert check_contract(_df(), CONTRACT, NOW) == []


def test_missing_column() -> None:
    v = _codes(_df().drop(columns=["price"]))
    assert v[("contract_column_missing", "price")]["severity"] == "error"


def test_type_mismatch() -> None:
    df = _df().assign(price=["x", "y", "z"])
    assert ("contract_type_mismatch", "price") in _codes(df)


def test_null_in_non_nullable() -> None:
    df = _df().assign(id=[1, None, 3])
    v = _codes(df)[("contract_null_not_allowed", "id")]
    assert v["count"] == 1 and "id" in v["message"] and v["message_es"]


def test_out_of_range() -> None:
    v = _codes(_df().assign(price=[-1.0, 2.0, 99.0]))[("contract_out_of_range", "price")]
    assert v["count"] == 2


def test_unexpected_value_and_regex() -> None:
    v = _codes(_df().assign(kind=["a", "z", "b"], code=["AB1", "bad", "EF3"]))
    assert v[("contract_unexpected_value", "kind")]["count"] == 1
    assert v[("contract_unexpected_value", "code")]["count"] == 1


def test_unparseable_dates() -> None:
    v = _codes(_df().assign(ts=["2026-12-01", "not a date", "2026-12-01"]))
    assert v[("contract_dates_unparseable", "ts")]["count"] == 1


def test_too_few_rows() -> None:
    v = _codes(_df().head(2))[("contract_too_few_rows", None)]
    assert v["count"] == 2
    # total_rows overrides the sample size
    assert check_contract(_df().head(2), CONTRACT, NOW, total_rows=500) == []


def test_stale_data_is_a_warning() -> None:
    v = _codes(_df().assign(ts=["2026-11-01", "2026-11-02", "2026-11-03"]))[("contract_stale_data", "ts")]
    assert v["severity"] == "warn"


def test_invalid_contract_raises() -> None:
    with pytest.raises(ValueError):
        check_contract(_df(), {"columns": [{"name": "x", "dtype": "money"}]}, NOW)


def test_endpoint(client) -> None:  # noqa: F811
    headers, _ws, ds = _setup(client)
    contract = {
        "columns": [
            {"name": "x", "dtype": "float"},
            {"name": "y", "dtype": "int", "min": 0, "max": 0},
            {"name": "nope", "dtype": "str"},
        ],
        "min_rows": 1000,
    }
    r = client.post("/api/v1/data-contracts/check", headers=headers, json={"data_source_id": ds, "contract": contract})
    assert r.status_code == 200, r.text
    body = r.json()
    codes = {(v["code"], v["column"]) for v in body["violations"]}
    assert {("contract_column_missing", "nope"), ("contract_out_of_range", "y"), ("contract_too_few_rows", None)} <= codes
    assert body["ok"] is False and body["rows"] == 300 and body["sampled"] is False
    bad = client.post(
        "/api/v1/data-contracts/check",
        headers=headers,
        json={"data_source_id": ds, "contract": {"columns": [{"name": "x", "dtype": "money"}]}},
    )
    assert bad.status_code == 422 and bad.json()["code"] == "contract_invalid"
    miss = client.post("/api/v1/data-contracts/check", headers=headers, json={"data_source_id": "nope", "contract": {}})
    assert miss.status_code == 404
