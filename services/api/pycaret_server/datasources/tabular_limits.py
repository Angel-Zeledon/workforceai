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
