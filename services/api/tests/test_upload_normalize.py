"""Excel / Parquet / JSON uploads are normalised to CSV at ingest.

Every downstream feature (profile, training, ...) then reads them as a plain
``csv_upload``. Fixtures are generated in-test; no binary blobs are committed.
"""

from __future__ import annotations

import io
import json
import zipfile
from collections.abc import Generator
from datetime import datetime

import pandas as pd
import pytest
from _timeouts import scaled_s
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

openpyxl = pytest.importorskip("openpyxl")
pytest.importorskip("pyarrow")


@pytest.fixture
def client(tmp_path, monkeypatch) -> Generator[TestClient]:
    db_file = tmp_path / "test.db"
    monkeypatch.setenv("PYCARET_DATABASE_URL", f"sqlite:///{db_file}")
    monkeypatch.setenv("PYCARET_JWT_SECRET", "test-secret-only-please")
    monkeypatch.setenv("PYCARET_ARTIFACT_DIR", str(tmp_path / "artifacts"))
    from pycaret_server.config import get_settings

    get_settings.cache_clear()
    from pycaret_server.db import session as sess_mod

    sess_mod.engine = create_engine(
        f"sqlite:///{db_file}", connect_args={"check_same_thread": False}, future=True
    )
    sess_mod.session_factory = sessionmaker(
        bind=sess_mod.engine, autocommit=False, autoflush=False, expire_on_commit=False
    )
    from pycaret_server.app import create_app
    from pycaret_server.db import Base
    from pycaret_server.runs.broker import event_broker
    from pycaret_server.runs.orchestrator import reset_orchestrator

    Base.metadata.create_all(sess_mod.engine)
    reset_orchestrator()
    event_broker.clear()
    with TestClient(create_app()) as c:
        yield c
    reset_orchestrator()
    event_broker.clear()


@pytest.fixture
def ctx(client: TestClient) -> tuple[TestClient, dict, str]:
    r = client.post(
        "/api/v1/setup/bootstrap",
        json={
            "email": "admin@example.com",
            "password": "supersecret",
            "display_name": "Admin",
            "workspace_name": "Default",
        },
    )
    assert r.status_code == 201, r.text
    headers = {"Authorization": f"Bearer {r.json()['access_token']}"}
    ws = client.get("/api/v1/workspaces", headers=headers).json()[0]["id"]
    return client, headers, ws


def _xlsx(sheets: dict[str, pd.DataFrame]) -> bytes:
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as w:
        for name, df in sheets.items():
            df.to_excel(w, sheet_name=name, index=False)
    return buf.getvalue()


def _post(ctx, route: str, fname: str, blob: bytes, **data):
    client, headers, ws = ctx
    return client.post(
        f"/api/v1/workspaces/{ws}/data-sources/{route}",
        headers=headers,
        files={"file": (fname, blob, "application/octet-stream")},
        data={"name": fname, **data},
    )


def _csv_text(ctx, ds: dict) -> str:
    from pycaret_server.datasources.uploads import read_upload_bytes

    return read_upload_bytes(ds["config"], workspace_id=ctx[2]).decode()


def test_xlsx_single_sheet_becomes_csv_upload(ctx) -> None:
    df = pd.DataFrame({"a": [1, 2, 3], "b": ["x", "y", "z"]})
    r = _post(ctx, "upload-excel", "one.xlsx", _xlsx({"Data": df}))
    assert r.status_code == 201, r.text
    ds = r.json()
    assert ds["kind"] == "csv_upload"
    cfg = ds["config"]
    assert (cfg["sheet_name"], cfg["sheet_names"], cfg["rows"]) == ("Data", ["Data"], 3)
    assert cfg["source_format"] == "excel"
    assert cfg["columns"] == ["a", "b"]
    client, headers, _ = ctx
    prof = client.get(f"/api/v1/data-sources/{ds['id']}/profile", headers=headers)
    assert prof.status_code == 200, prof.text
    assert prof.json()["shape"] == {"rows": 3, "cols": 2}


def test_xlsx_multi_sheet_default_is_first_non_empty_and_pick_works(ctx) -> None:
    sheets = {
        "Empty": pd.DataFrame(),
        "Sales": pd.DataFrame({"q": [1, 2], "v": [10.5, 20.5]}),
        "Other": pd.DataFrame({"c": [9, 8, 7]}),
    }
    blob = _xlsx(sheets)
    client, headers, ws = ctx
    insp = client.post(
        f"/api/v1/workspaces/{ws}/data-sources/inspect-excel",
        headers=headers,
        files={"file": ("b.xlsx", blob, "application/octet-stream")},
    )
    assert insp.status_code == 200, insp.text
    body = insp.json()
    assert [s["name"] for s in body["sheets"]] == ["Empty", "Sales", "Other"]
    assert body["default_sheet"] == "Sales"
    assert body["sheets"][2] == {"name": "Other", "rows": 3, "columns": 1}

    default = _post(ctx, "upload-excel", "d.xlsx", blob)
    assert default.json()["config"]["sheet_name"] == "Sales"
    picked = _post(ctx, "upload-excel", "p.xlsx", blob, sheet_name="Other")
    assert picked.json()["config"]["columns"] == ["c"]
    missing = _post(ctx, "upload-excel", "m.xlsx", blob, sheet_name="Nope")
    assert missing.status_code == 422
    assert missing.json()["code"] == "excel_sheet_not_found"


def test_xlsx_dates_parsed_and_formulas_use_cached_values(ctx, tmp_path) -> None:
    wb = openpyxl.Workbook()
    sheet = wb.active
    sheet.append(["day", "n", "double"])
    sheet.append([datetime(2024, 1, 5), 2, 0])
    sheet.append([datetime(2024, 1, 6), 4, 0])
    src = tmp_path / "f.xlsx"
    wb.save(src)
    # openpyxl writes formulas without cached values; inject them as Excel would.
    out = tmp_path / "g.xlsx"
    with zipfile.ZipFile(src) as zin, zipfile.ZipFile(out, "w") as zout:
        for item in zin.infolist():
            data = zin.read(item.filename)
            if item.filename == "xl/worksheets/sheet1.xml":
                xml = data.decode()
                for ref, f, v in (("C2", "B2*2", 4), ("C3", "B3*2", 8)):
                    cell = f'<c r="{ref}" t="n"><v>0</v></c>'
                    assert cell in xml, xml
                    xml = xml.replace(cell, f'<c r="{ref}"><f>{f}</f><v>{v}</v></c>')
                data = xml.encode()
            zout.writestr(item, data)
    r = _post(ctx, "upload-excel", "f.xlsx", out.read_bytes())
    assert r.status_code == 201, r.text
    lines = _csv_text(ctx, r.json()).strip().splitlines()
    assert lines[0] == "day,n,double"
    assert lines[1].startswith("2024-01-05,2,4")
    assert lines[2].startswith("2024-01-06,4,8")


def test_xls_protected_corrupt_and_empty_are_coded_422(ctx) -> None:
    ole = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 600
    r = _post(ctx, "upload-excel", "old.xls", ole)
    assert (r.status_code, r.json()["code"]) == (422, "excel_xls_not_supported")
    enc = ole + "EncryptedPackage".encode("utf-16-le") + b"\x00" * 64
    r = _post(ctx, "upload-excel", "locked.xlsx", enc)
    assert (r.status_code, r.json()["code"]) == (422, "excel_password_protected")
    r = _post(ctx, "upload-excel", "bad.xlsx", b"PK\x03\x04 definitely not a zip")
    assert (r.status_code, r.json()["code"]) == (422, "excel_corrupt")
    r = _post(ctx, "upload-excel", "empty.xlsx", _xlsx({"S": pd.DataFrame({"a": []})}))
    assert (r.status_code, r.json()["code"]) == (422, "excel_empty")


def test_parquet_upload_is_normalised(ctx) -> None:
    buf = io.BytesIO()
    pd.DataFrame({"a": [1, 2, 3], "b": ["x", "y", "z"]}).to_parquet(buf)
    r = _post(ctx, "upload-parquet", "d.parquet", buf.getvalue())
    assert r.status_code == 201, r.text
    ds = r.json()
    assert ds["kind"] == "csv_upload" and ds["config"]["source_format"] == "parquet"
    assert ds["config"]["rows"] == 3
    r = _post(ctx, "upload-parquet", "x.parquet", b"not parquet")
    assert (r.status_code, r.json()["code"]) == (422, "parquet_unreadable")


@pytest.mark.parametrize(
    ("fname", "blob"),
    [
        ("recs.json", json.dumps([{"a": 1, "b": "x"}, {"a": 2, "b": "y"}]).encode()),
        ("recs.jsonl", b'{"a": 1, "b": "x"}\n{"a": 2, "b": "y"}\n'),
        ("wrapped.json", json.dumps({"data": [{"a": 1, "b": "x"}, {"a": 2, "b": "y"}]}).encode()),
    ],
)
def test_json_upload_is_normalised(ctx, fname: str, blob: bytes) -> None:
    r = _post(ctx, "upload-json", fname, blob)
    assert r.status_code == 201, r.text
    cfg = r.json()["config"]
    assert (cfg["rows"], cfg["columns"], cfg["source_format"]) == (2, ["a", "b"], "json")


def test_json_garbage_is_coded_422(ctx) -> None:
    r = _post(ctx, "upload-json", "x.json", b"{not json")
    assert (r.status_code, r.json()["code"]) == (422, "json_unreadable")


def test_training_run_from_xlsx_derived_dataset(ctx) -> None:
    client, headers, ws = ctx
    n = 60
    df = pd.DataFrame(
        {
            "f1": [i % 7 + (i % 2) * 3 for i in range(n)],
            "f2": [(i * 13) % 11 for i in range(n)],
            "target": [i % 2 for i in range(n)],
        }
    )
    ds = _post(ctx, "upload-excel", "train.xlsx", _xlsx({"train": df})).json()
    p_id = client.post(
        f"/api/v1/workspaces/{ws}/projects", json={"name": "xlsx-proj"}, headers=headers
    ).json()["id"]
    exp = client.post(
        f"/api/v1/projects/{p_id}/experiments",
        json={
            "name": "from-xlsx",
            "task": "classification",
            "target": "target",
            "setup_params": {"session_id": 1, "fold": 2, "verbose": False},
        },
        headers=headers,
    )
    assert exp.status_code == 201, exp.text
    r = client.post(
        f"/api/v1/experiments/{exp.json()['id']}/runs",
        json={
            "plan": "create",
            "model_id": "lr",
            "data_source_id": ds["id"],
            "target": "target",
            "plan_params": {"verbose": False},
        },
        headers=headers,
    )
    assert r.status_code == 202, r.text
    run_id = r.json()["id"]
    done = client.post(f"/api/v1/runs/{run_id}/wait?timeout_s={scaled_s(120)}", headers=headers)
    assert done.status_code == 200
    assert done.json()["status"] == "succeeded", done.json().get("error")
