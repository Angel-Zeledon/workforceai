"""Cheap pre-parse checks for compressed tabular files.

An ``.xlsx`` workbook is a zip archive and Parquet pages are compressed, so
a file under the upload cap can still expand to many gigabytes when parsed.
These helpers read only the zip directory or the Parquet footer, so the
caller can refuse such a file before pandas decodes it.
"""

from __future__ import annotations

import io
import zipfile
from dataclasses import dataclass
from pathlib import Path

Source = str | Path | bytes

#: Leading bytes of the two Excel container formats.
XLSX_MAGIC = b"PK\x03\x04"
XLS_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"


class DecompressedTooLarge(ValueError):
    """The file would expand past the configured decompressed-size cap."""


class TableTooLarge(DecompressedTooLarge):
    """The table has more columns or cells than the server accepts.

    ``code`` / ``params`` follow ``errors.ApiError`` (``upload_too_many_columns``
    or ``upload_too_many_cells``).
    """

    def __init__(self, code: str, message: str, **params: int) -> None:
        super().__init__(message)
        self.code = code
        self.params = params


#: Longest first line read to count a CSV's columns.
_MAX_HEADER_CHARS = 8 * 1024 * 1024


#: Formats pandas holds as Python objects (Excel, JSON) get this fraction of
#: ``upload_max_cells``: such a cell takes about ten times the memory.
OBJECT_CELLS_DIVISOR = 10


def check_table_shape(rows: int, columns: int, *, objects: bool = False) -> None:
    """Raise :class:`TableTooLarge` past ``upload_max_columns`` / ``upload_max_cells``.

    Called before pandas builds the table, so a file that is small on disk
    (sparse JSON records, a workbook with one far cell, a header with a
    million names) cannot exhaust memory.
    """
    from pycaret_server.config import get_settings

    s = get_settings()
    max_cells = s.upload_max_cells // (OBJECT_CELLS_DIVISOR if objects else 1)
    if columns > s.upload_max_columns:
        raise TableTooLarge(
            "upload_too_many_columns",
            f"the file has {columns} columns, more than the {s.upload_max_columns} allowed",
            columns=columns,
            cap=s.upload_max_columns,
        )
    if rows * columns > max_cells:
        raise TableTooLarge(
            "upload_too_many_cells",
            f"the table has {rows * columns} cells (rows x columns), more than the "
            f"{max_cells} allowed",
            cells=rows * columns,
            cap=max_cells,
        )


def csv_header_columns(source: Source) -> int:
    """Number of columns in a CSV's first line, without parsing the file."""
    import csv

    with _open(source) as fh:
        head = fh.readline(_MAX_HEADER_CHARS).decode("utf-8", "replace")
    if len(head) >= _MAX_HEADER_CHARS:
        return head.count(",") + 1
    from pycaret_server.config import get_settings

    if head.count(",") <= get_settings().upload_max_columns:
        return head.count(",") + 1
    try:  # quoted commas only overcount, so parse just the suspicious case
        return len(next(csv.reader([head])))
    except (csv.Error, StopIteration):
        return head.count(",") + 1


def _open(source: Source):
    return io.BytesIO(source) if isinstance(source, bytes) else open(source, "rb")  # noqa: SIM115


def sniff_excel_suffix(head: bytes) -> str | None:
    """``".xlsx"`` or ``".xls"`` from the file's first bytes, else ``None``."""
    if head.startswith(XLSX_MAGIC):
        return ".xlsx"
    if head.startswith(XLS_MAGIC):
        return ".xls"
    return None


def zip_uncompressed_size(source: Source, max_entries: int | None = None) -> int | None:
    """Sum of the declared member sizes of a zip archive; ``None`` if not a zip.

    Raises :class:`DecompressedTooLarge` when the archive declares more than
    ``max_entries`` members (default ``upload_max_zip_entries``).
    """
    if max_entries is None:
        from pycaret_server.config import get_settings

        max_entries = get_settings().upload_max_zip_entries
    with _open(source) as fh:
        try:
            with zipfile.ZipFile(fh) as zf:
                if len(zf.filelist) > max_entries:
                    raise DecompressedTooLarge(
                        f"the file holds {len(zf.filelist):,} zip entries, more than the "
                        f"{max_entries:,} allowed (PYCARET_UPLOAD_MAX_ZIP_ENTRIES)"
                    )
                return sum(max(0, i.file_size) for i in zf.infolist())
        except zipfile.BadZipFile:
            return None


@dataclass(frozen=True)
class ParquetInfo:
    columns: list[str]
    rows: int
    uncompressed_bytes: int


def parquet_info(source: Source) -> ParquetInfo:
    """Column names, row count and uncompressed size from the Parquet footer."""
    import pyarrow.parquet as pq

    with _open(source) as fh:
        pf = pq.ParquetFile(fh)
        md = pf.metadata
        size = sum(md.row_group(i).total_byte_size for i in range(md.num_row_groups))
        return ParquetInfo(
            columns=[str(n) for n in pf.schema_arrow.names],
            rows=int(md.num_rows),
            uncompressed_bytes=int(size),
        )


def check_decompressed(size: int | None, cap: int) -> None:
    """Raise :class:`DecompressedTooLarge` when ``size`` exceeds ``cap``."""
    if size is not None and size > cap:
        raise DecompressedTooLarge(
            f"the file would decompress to {size:,} bytes, more than the "
            f"{cap:,}-byte limit; split it or ask an administrator to raise "
            "PYCARET_UPLOAD_MAX_DECOMPRESSED_BYTES"
        )
