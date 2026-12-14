"""Normalise uploaded tabular files (Excel, Parquet, JSON/JSONL) to CSV.

The training path, the profile endpoint, drift, batch predictions and the
dataset pickers all read a ``csv_upload`` DataSource. Rather than teach each
of them four formats, the upload routes convert the chosen sheet / file to
CSV once, at ingest, and register it as a ``csv_upload``. Every failure here
is a :class:`NormalizeError` carrying a snake_case code the web app localises.
"""

from __future__ import annotations

import io
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pycaret_server.datasources.tabular_limits import check_table_shape

#: Encrypted OOXML workbooks are OLE2 containers holding this stream.
_ENCRYPTED_MARKER = "EncryptedPackage".encode("utf-16-le")


class NormalizeError(Exception):
    """A coded, localisable ingest failure (always HTTP 422)."""

    def __init__(self, code: str, message: str, **params: Any) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.params = params


@dataclass(frozen=True)
class SheetInfo:
    name: str
    rows: int
    columns: int

    @property
    def empty(self) -> bool:
        return self.rows == 0 or self.columns == 0


def check_excel_container(path: Path) -> str:
    """Return ``".xlsx"`` for a readable-looking workbook, else raise.

    Legacy ``.xls`` and password-protected workbooks (both OLE2) are told
    apart by the encrypted-package stream name.
    """
    with path.open("rb") as fh:
        head = fh.read(8)
    if head.startswith(b"PK\x03\x04"):
        return ".xlsx"
    if head.startswith(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"):
        if _ENCRYPTED_MARKER in path.read_bytes()[:4_000_000]:
            raise NormalizeError(
                "excel_password_protected",
                "the workbook is password-protected; remove the password and upload it again",
            )
        raise NormalizeError(
            "excel_xls_not_supported",
            "legacy .xls workbooks are not supported; save the file as .xlsx and upload it again",
        )
    raise NormalizeError("excel_corrupt", "the file is not a valid Excel workbook (.xlsx)")


def _open_workbook(path: Path):
    import openpyxl

    try:
        # A file object: openpyxl rejects staged names without an .xlsx suffix.
        return openpyxl.load_workbook(io.BytesIO(path.read_bytes()), read_only=True, data_only=True)
    except Exception as exc:  # noqa: BLE001
        raise NormalizeError(
            "excel_corrupt", "the file is not a valid Excel workbook (.xlsx)"
        ) from exc


def inspect_excel(path: Path) -> list[SheetInfo]:
    """Sheet names with their used size. Formulas read as cached values."""
    check_excel_container(path)
    wb = _open_workbook(path)
    try:
        sheets: list[SheetInfo] = []
        for ws in wb.worksheets:
            rows = cols = 0
            for i, row in enumerate(ws.iter_rows(values_only=True), start=1):
                if any(c is not None and str(c).strip() != "" for c in row):
                    rows = i
                    cols = max(cols, max(j for j, c in enumerate(row, 1) if c is not None))
            sheets.append(SheetInfo(str(ws.title), max(0, rows - 1), cols))
    finally:
        wb.close()
    if not sheets or all(s.empty for s in sheets):
        raise NormalizeError("excel_empty", "the workbook has no data")
    return sheets


def inspect_excel_bytes(blob: bytes) -> list[SheetInfo]:
    """Sheet sizes of a workbook held in memory; ``[]`` when it is not a readable one."""
    import tempfile

    with tempfile.TemporaryDirectory(prefix="pycaret-xlsx-") as tmp:
        path = Path(tmp) / "book.xlsx"
        path.write_bytes(blob)
        try:
            return inspect_excel(path)
        except NormalizeError:
            return []  # the caller's own parse reports what is wrong with it


def default_sheet(sheets: list[SheetInfo]) -> str:
    """First sheet that holds data (a header plus at least one row)."""
    return next((s.name for s in sheets if not s.empty), sheets[0].name)


def excel_to_csv(path: Path, out: Path, sheet_name: str | None) -> tuple[list[SheetInfo], str, int]:
    """Write the chosen sheet to ``out``; return ``(sheets, sheet, rows)``."""
    import pandas as pd

    sheets = inspect_excel(path)
    sheet = sheet_name or default_sheet(sheets)
    if sheet not in {s.name for s in sheets}:
        raise NormalizeError(
            "excel_sheet_not_found", f"sheet {sheet!r} not found in the workbook", sheet=sheet
        )
    # pandas pads every row to the widest one: refuse a far-off cell up front.
    chosen = next(s for s in sheets if s.name == sheet)
    check_table_shape(chosen.rows, chosen.columns, objects=True)
    try:
        df = pd.read_excel(io.BytesIO(path.read_bytes()), sheet_name=sheet, engine="openpyxl")
    except Exception as exc:  # noqa: BLE001
        raise NormalizeError(
            "excel_corrupt", "the file is not a valid Excel workbook (.xlsx)"
        ) from exc
    df = _clean_frame(df)
    if df.shape[1] == 0 or len(df) == 0:
        raise NormalizeError("excel_empty", f"sheet {sheet!r} has no data", sheet=sheet)
    _write_csv(df, out)
    return sheets, sheet, int(len(df))


def parquet_to_csv(path: Path, out: Path) -> int:
    import pandas as pd

    try:
        df = pd.read_parquet(path)
    except Exception as exc:  # noqa: BLE001
        raise NormalizeError(
            "parquet_unreadable", "the file is not a readable Parquet file"
        ) from exc
    df = _clean_frame(df.reset_index(drop=True))
    if df.shape[1] == 0 or len(df) == 0:
        raise NormalizeError("file_empty", "the file has no data")
    _write_csv(df, out)
    return int(len(df))


def json_to_csv(path: Path, out: Path) -> int:
    """JSON array of records, an object holding one, or JSON Lines."""
    import pandas as pd

    text = path.read_text(encoding="utf-8-sig", errors="replace").strip()
    records: Any
    try:
        records = json.loads(text)
    except ValueError:
        try:
            records = [json.loads(line) for line in text.splitlines() if line.strip()]
        except ValueError as exc:
            raise NormalizeError(
                "json_unreadable", "the file is not valid JSON or JSON Lines"
            ) from exc
    if isinstance(records, dict):
        lists = [v for v in records.values() if isinstance(v, list)]
        records = lists[0] if len(lists) == 1 else [records]
    if not isinstance(records, list) or not all(isinstance(r, dict) for r in records):
        raise NormalizeError("json_unreadable", "the JSON must be a list of records (objects)")
    # Records with different keys make a table as wide as the union of them.
    keys: set[str] = set()
    for r in records:
        keys.update(_flat_keys(r))
        check_table_shape(len(records), len(keys), objects=True)
    df = _clean_frame(pd.json_normalize(records))
    if df.shape[1] == 0 or len(df) == 0:
        raise NormalizeError("file_empty", "the file has no data")
    _write_csv(df, out)
    return int(len(df))


def _flat_keys(record: dict[str, Any], prefix: str = "") -> set[str]:
    """Column names ``pd.json_normalize`` gives one record."""
    out: set[str] = set()
    for k, v in record.items():
        name = f"{prefix}{k}"
        if isinstance(v, dict) and v:
            out |= _flat_keys(v, f"{name}.")
        else:
            out.add(name)
    return out


def _clean_frame(df):
    df = df.dropna(how="all").dropna(axis=1, how="all")
    df.columns = [str(c).strip() for c in df.columns]
    return df


def _write_csv(df, out: Path) -> None:
    df.to_csv(out, index=False, encoding="utf-8")


# ---------------------------------------------------------------- w1-connectors
# More formats (ODS, Avro, ORC, XML, legacy .xls, delimiter / header-row options, .gz / .zip).
# The readers live in ``pycaret_server.connectors.formats``; these wrappers keep the converter
# style of this module: read one table, write the canonical CSV, return the row count.
#
# New NormalizeError codes: file_format_unsupported, avro_unreadable, orc_unreadable,
# xml_unreadable, ods_unreadable, xls_unreadable, xls_needs_xlrd, zip_member_required,
# zip_member_not_found, compressed_unreadable, header_row_out_of_range, encoding_unreadable,
# delimiter_unreadable, upload_too_many_rows.


def file_to_csv(
    path: Path,
    out: Path,
    fmt: str | None = None,
    options: Any = None,
    *,
    filename: str | None = None,
) -> int:
    """Read ``path`` as ``fmt`` (``None``: detect) with ``options`` and write the CSV; returns rows."""
    from pycaret_server.connectors import formats

    df = formats.read_table(path, fmt, options, filename=filename)
    _write_csv(df, out)
    return int(len(df))


def ods_to_csv(path: Path, out: Path, sheet_name: str | None = None, header_row: int = 1) -> int:
    from pycaret_server.connectors.formats import FileOptions

    return file_to_csv(path, out, "ods", FileOptions(sheet_name=sheet_name, header_row=header_row))


def avro_to_csv(path: Path, out: Path) -> int:
    return file_to_csv(path, out, "avro")


def orc_to_csv(path: Path, out: Path) -> int:
    return file_to_csv(path, out, "orc")


def xml_to_csv(path: Path, out: Path, record_path: str | None = None) -> int:
    from pycaret_server.connectors.formats import FileOptions

    return file_to_csv(path, out, "xml", FileOptions(record_path=record_path))


def xls_to_csv(path: Path, out: Path, sheet_name: str | None = None, header_row: int = 1) -> int:
    from pycaret_server.connectors.formats import FileOptions

    return file_to_csv(path, out, "excel", FileOptions(sheet_name=sheet_name, header_row=header_row))


def delimited_to_csv(path: Path, out: Path, options: Any = None, fmt: str = "csv") -> int:
    return file_to_csv(path, out, fmt, options)
