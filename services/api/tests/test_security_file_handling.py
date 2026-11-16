"""Security fixes for file parsing and derived storage (audit P-FL).

- FL-2: upload parsing runs off the event loop and Parquet uploads read only
  metadata; decompressed-size, row and column caps for uploads and batch input.
- FL-3: plot rendering from an object store leaves no pickle in the temp dir.
- FL-5: the Excel upload extension comes from the file content, not its name.
- FL-6: the anomaly-plot cache is purged with its trial (directly or through
  experiment / project / workspace deletion) and has a size cap.
"""

from __future__ import annotations

import asyncio
import io
import os
import time

import pandas as pd
import pytest
from _project_world import client, make_world  # noqa: F401

openpyxl = pytest.importorskip("openpyxl")
pyarrow = pytest.importorskip("pyarrow")


def _xlsx_bytes(df: pd.DataFrame | None = None) -> bytes:
    buf = io.BytesIO()
    (df if df is not None else pd.DataFrame({"a": [1, 2, 3], "b": ["x", "y", "z"]})).to_excel(
        buf, index=False
    )
    return buf.getvalue()


def _parquet_bytes(df: pd.DataFrame | None = None) -> bytes:
    buf = io.BytesIO()
    (df if df is not None else pd.DataFrame({"a": [1, 2, 3], "b": ["x", "y", "z"]})).to_parquet(buf)
    return buf.getvalue()


def _reset_settings(monkeypatch, **env: str) -> None:
    from pycaret_server.config import get_settings

    for k, v in env.items():
        monkeypatch.setenv(k, v)
    get_settings.cache_clear()


def _stored_path(ds_id: str) -> str:
    from pycaret_server.db import DataSource
    from pycaret_server.db import session as sess_mod

    with sess_mod.session_factory() as db:
        return db.get(DataSource, ds_id).config["path"]


# ------------------------------------------------------------------ FL-5


@pytest.mark.parametrize("filename", ["evil.html", "book.xls", "book", "x.xlsx.php"])
def test_excel_extension_comes_from_content_not_filename(client, filename):  # noqa: F811
    w = make_world(client)
    r = client.post(
        f"/api/v1/workspaces/{w.ws}/data-sources/upload-excel",
        headers=w.h("admin"),
        files={"file": (filename, _xlsx_bytes(), "application/octet-stream")},
        data={"name": f"ds-{filename}"},
    )
    assert r.status_code == 201, r.text
    assert _stored_path(r.json()["id"]).endswith(".xlsx")


def test_excel_upload_rejects_content_that_is_not_a_workbook(client):  # noqa: F811
    w = make_world(client)
    r = client.post(
        f"/api/v1/workspaces/{w.ws}/data-sources/upload-excel",
        headers=w.h("admin"),
        files={"file": ("book.xlsx", b"a,b\n1,2\n", "application/vnd.ms-excel")},
        data={"name": "csv-in-disguise"},
    )
    assert r.status_code == 400, r.text


# ------------------------------------------------------------------ FL-2


def test_upload_parsing_runs_off_the_event_loop(client, monkeypatch):  # noqa: F811
    from pycaret_server.api import data_sources

    on_loop: list[bool] = []
    for name in ("_csv_summary", "_excel_summary", "_parquet_summary"):
        real = getattr(data_sources, name)

        def _spy(*a, _real=real, **kw):
            try:
                asyncio.get_running_loop()
                on_loop.append(True)
            except RuntimeError:
                on_loop.append(False)
            return _real(*a, **kw)

        monkeypatch.setattr(data_sources, name, _spy)

    w = make_world(client)
    for route, fname, blob in (
        ("upload", "t.csv", b"a,b\n1,2\n3,4\n"),
        ("upload-excel", "t.xlsx", _xlsx_bytes()),
        ("upload-parquet", "t.parquet", _parquet_bytes()),
    ):
        r = client.post(
            f"/api/v1/workspaces/{w.ws}/data-sources/{route}",
            headers=w.h("admin"),
            files={"file": (fname, blob, "application/octet-stream")},
            data={"name": f"ds-{route}"},
        )
        assert r.status_code == 201, r.text
    assert on_loop == [False, False, False]


def test_parquet_upload_reads_metadata_not_the_whole_file(client, monkeypatch):  # noqa: F811
    from pycaret_server.api import data_sources

    def _no_full_read(*_a, **_kw):
        raise AssertionError("the whole Parquet file was decoded")

    monkeypatch.setattr(data_sources.pd, "read_parquet", _no_full_read)
    w = make_world(client)
    df = pd.DataFrame({"a": range(50), "b": ["x"] * 50})
    r = client.post(
        f"/api/v1/workspaces/{w.ws}/data-sources/upload-parquet",
        headers=w.h("admin"),
        files={"file": ("t.parquet", _parquet_bytes(df), "application/octet-stream")},
        data={"name": "meta-only"},
    )
    assert r.status_code == 201, r.text
    cfg = r.json()["config"]
    assert cfg["rows"] == 50
    assert cfg["columns"] == ["a", "b"]


@pytest.mark.parametrize(
    ("route", "fname", "blob_fn"),
    [("upload-excel", "t.xlsx", _xlsx_bytes), ("upload-parquet", "t.parquet", _parquet_bytes)],
)
def test_upload_rejects_a_decompression_bomb(client, monkeypatch, route, fname, blob_fn):  # noqa: F811
    w = make_world(client)
    _reset_settings(monkeypatch, PYCARET_UPLOAD_MAX_DECOMPRESSED_BYTES="64")
    big = pd.DataFrame({"a": ["same text repeated"] * 2000})
    r = client.post(
        f"/api/v1/workspaces/{w.ws}/data-sources/{route}",
        headers=w.h("admin"),
        files={"file": (fname, blob_fn(big), "application/octet-stream")},
        data={"name": "bomb"},
    )
    assert r.status_code == 413, r.text
    assert "decompress" in r.json()["detail"]


def test_batch_input_caps_rows_columns_and_decompressed_size(monkeypatch, tmp_path):
    from pycaret_server import batch_predictions as svc

    monkeypatch.setenv("PYCARET_ARTIFACT_DIR", str(tmp_path))
    df = pd.DataFrame({f"c{i}": range(20) for i in range(5)})
    csv = df.to_csv(index=False).encode()

    _reset_settings(monkeypatch, PYCARET_BATCH_MAX_ROWS="10")
    for fmt, blob in (("csv", csv), ("parquet", _parquet_bytes(df)), ("excel", _xlsx_bytes(df))):
        with pytest.raises(svc.BatchError, match="rows"):
            svc.read_frame(blob, fmt)

    _reset_settings(monkeypatch, PYCARET_BATCH_MAX_ROWS="1000", PYCARET_BATCH_MAX_COLUMNS="3")
    for fmt, blob in (("csv", csv), ("parquet", _parquet_bytes(df)), ("excel", _xlsx_bytes(df))):
        with pytest.raises(svc.BatchError, match="columns"):
            svc.read_frame(blob, fmt)

    _reset_settings(
        monkeypatch, PYCARET_BATCH_MAX_COLUMNS="100", PYCARET_UPLOAD_MAX_DECOMPRESSED_BYTES="64"
    )
    for fmt, blob in (("parquet", _parquet_bytes(df)), ("excel", _xlsx_bytes(df))):
        with pytest.raises(svc.BatchError, match="decompress"):
            svc.read_frame(blob, fmt)

    _reset_settings(monkeypatch, PYCARET_UPLOAD_MAX_DECOMPRESSED_BYTES=str(1 << 30))
    for fmt, blob in (("csv", csv), ("parquet", _parquet_bytes(df)), ("excel", _xlsx_bytes(df))):
        assert svc.read_frame(blob, fmt).shape == (20, 5)
    from pycaret_server.config import get_settings

    get_settings.cache_clear()


# ------------------------------------------------------------------ FL-3


def test_object_store_plot_load_leaves_no_temp_pickle(monkeypatch, tmp_path):
    import tempfile

    import joblib

    from pycaret_server.api import plots

    buf = io.BytesIO()
    joblib.dump({"model": "fitted"}, buf)

    class _Store:
        def get_bytes(self, uri: str) -> bytes:
            return buf.getvalue()

    import pycaret_server.storage as storage

    monkeypatch.setattr(storage, "get_object_store", lambda: _Store())
    tmp = tmp_path / "tmp"
    tmp.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(tmp))
    assert plots._load_pipeline_artifact("s3://bucket/runs/x/pipeline.pkl") == {"model": "fitted"}
    assert list(tmp.iterdir()) == []


# ------------------------------------------------------------------ FL-6


def _seed_cache(trial_id: str) -> object:
    from pathlib import Path

    from pycaret_server.config import get_settings

    d = Path(get_settings().artifact_dir) / "plot-cache" / trial_id
    d.mkdir(parents=True, exist_ok=True)
    (d / "score_distribution-abc-100.json").write_text("{}", encoding="utf-8")
    return d


def test_deleting_a_trial_purges_its_plot_cache(client):  # noqa: F811
    w = make_world(client)
    mine, other = _seed_cache(w.trial), _seed_cache("some-other-trial")
    r = client.delete(f"/api/v1/trials/{w.trial}", headers=w.h("admin"))
    assert r.status_code == 204, r.text
    assert not mine.exists()
    assert other.exists()


def test_deleting_an_experiment_purges_its_trials_plot_cache(client):  # noqa: F811
    w = make_world(client)
    mine = _seed_cache(w.trial)
    r = client.delete(
        f"/api/v1/projects/{w.project}/experiments/{w.experiment}", headers=w.h("admin")
    )
    assert r.status_code == 204, r.text
    assert not mine.exists()


def test_deleting_a_project_purges_its_trials_plot_cache(client):  # noqa: F811
    w = make_world(client)
    mine = _seed_cache(w.trial)
    r = client.delete(f"/api/v1/workspaces/{w.ws}/projects/{w.project}", headers=w.h("admin"))
    assert r.status_code == 204, r.text
    assert not mine.exists()


def test_deleting_a_workspace_purges_its_trials_plot_cache(client):  # noqa: F811
    w = make_world(client)
    mine, other = _seed_cache(w.trial), _seed_cache("some-other-trial")
    r = client.delete(f"/api/v1/workspaces/{w.ws}", headers=w.h("admin"))
    assert r.status_code == 204, r.text
    assert not mine.exists()
    assert other.exists()


def test_plot_cache_is_size_capped_oldest_first(monkeypatch, tmp_path):
    from pycaret_server.api import plots

    _reset_settings(monkeypatch, PYCARET_PLOT_CACHE_MAX_BYTES="2500")
    root = tmp_path / "plot-cache"
    payload = {"x": "y" * 1000}
    paths = [root / f"t{i}" / "score_distribution-abc-100.json" for i in range(4)]
    for i, p in enumerate(paths):
        plots._write_plot_cache(p, payload)
        past = time.time() - 100 + i
        os.utime(p, (past, past))
    plots._write_plot_cache(root / "t9" / "anomaly_map-abc-100.json", payload)
    kept = sorted(p.parent.name for p in root.rglob("*.json"))
    assert kept == ["t3", "t9"]
    assert not (root / "t0").exists()  # emptied trial dirs are removed too
    from pycaret_server.config import get_settings

    get_settings.cache_clear()
