"""Real round-trip tests for the Excel + Parquet datasource drivers.

Unlike the SQL/cloud drivers (which need a mocked boundary — no live
database in CI), Excel/Parquet are local-file drivers: we can write a
real workbook / parquet file to a temp dir and drive the actual driver
code end-to-end, no mocking needed. Skips cleanly if the optional
``openpyxl`` / ``pyarrow`` extras aren't installed.
"""

from __future__ import annotations

import pandas as pd
import pytest

openpyxl = pytest.importorskip("openpyxl")
pyarrow = pytest.importorskip("pyarrow")


@pytest.fixture(autouse=True)
def _local_object_store(tmp_path, monkeypatch):
    """Point the ObjectStore at a temp dir so ``store.get_bytes`` resolves
    the bare filesystem paths these tests write to."""
    monkeypatch.setenv("PYCARET_ARTIFACT_DIR", str(tmp_path / "artifacts"))
    from pycaret_server.config import get_settings

    get_settings.cache_clear()
    from pycaret_server.storage import reset_for_tests

    reset_for_tests()
    yield
    reset_for_tests()
    get_settings.cache_clear()


_WS = "ws-test"


def _upload_dir(tmp_path):
    """Uploads are only read from ``artifact_dir/data-sources/<ws>/`` (DC-1, sdc2)."""
    d = tmp_path / "artifacts" / "data-sources" / _WS
    d.mkdir(parents=True, exist_ok=True)
    return d


def _cfg(path, **extra):
    """A driver config as ``resolve_datasource_read`` hands it over: workspace-stamped."""
    from pycaret_server.datasources.uploads import UPLOAD_WORKSPACE_KEY

    return {"path": str(path), UPLOAD_WORKSPACE_KEY: _WS, **extra}


def _sample_df() -> pd.DataFrame:
    return pd.DataFrame({"a": [1, 2, 3], "b": ["x", "y", None]})


class TestExcelUploadDriver:
    def test_read_full_and_introspect_default_sheet(self, tmp_path):
        from pycaret_server.datasources.excel_driver import ExcelUploadDriver

        path = _upload_dir(tmp_path) / "book.xlsx"
        with pd.ExcelWriter(path) as writer:
            _sample_df().to_excel(writer, sheet_name="Sheet1", index=False)
            pd.DataFrame({"c": [9, 8]}).to_excel(writer, sheet_name="Sheet2", index=False)

        driver = ExcelUploadDriver()
        config = _cfg(path)

        ok, err = driver.test_connection(config=config, secret_value=None)
        assert ok, err

        tables = driver.list_tables(config=config, secret_value=None)
        assert tables == ["Sheet1", "Sheet2"]

        df = driver.read_full(config=config, secret_value=None)
        assert list(df.columns) == ["a", "b"]
        assert len(df) == 3

        schema = driver.introspect(config=config, secret_value=None, sample_rows=2)
        assert schema.row_count == 3
        assert {c["name"] for c in schema.columns} == {"a", "b"}
        assert len(schema.sample_rows) == 2

    def test_read_full_honours_sheet_name(self, tmp_path):
        from pycaret_server.datasources.excel_driver import ExcelUploadDriver

        path = _upload_dir(tmp_path) / "book2.xlsx"
        with pd.ExcelWriter(path) as writer:
            _sample_df().to_excel(writer, sheet_name="Sheet1", index=False)
            pd.DataFrame({"c": [9, 8]}).to_excel(writer, sheet_name="Sheet2", index=False)

        driver = ExcelUploadDriver()
        df = driver.read_full(config=_cfg(path, sheet_name="Sheet2"), secret_value=None)
        assert list(df.columns) == ["c"]

    def test_test_connection_reports_missing_file(self):
        from pycaret_server.datasources.excel_driver import ExcelUploadDriver

        driver = ExcelUploadDriver()
        ok, err = driver.test_connection(config=_cfg("does-not-exist.xlsx"), secret_value=None)
        assert not ok
        assert err


class TestParquetUploadDriver:
    def test_read_full_and_introspect(self, tmp_path):
        from pycaret_server.datasources.parquet_driver import ParquetUploadDriver

        path = _upload_dir(tmp_path) / "data.parquet"
        _sample_df().to_parquet(path)

        driver = ParquetUploadDriver()
        config = _cfg(path, name="orders")

        ok, err = driver.test_connection(config=config, secret_value=None)
        assert ok, err

        assert driver.list_tables(config=config, secret_value=None) == ["orders"]

        df = driver.read_full(config=config, secret_value=None)
        assert list(df.columns) == ["a", "b"]
        assert len(df) == 3

        schema = driver.introspect(config=config, secret_value=None, sample_rows=2)
        assert schema.row_count == 3
        assert len(schema.sample_rows) == 2

    def test_test_connection_reports_missing_file(self):
        from pycaret_server.datasources.parquet_driver import ParquetUploadDriver

        driver = ParquetUploadDriver()
        ok, err = driver.test_connection(config=_cfg("does-not-exist.parquet"), secret_value=None)
        assert not ok
        assert err
