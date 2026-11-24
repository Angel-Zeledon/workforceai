"""Read the CSV files people really have.

A spreadsheet in a Spanish, French or German locale saves "CSV" with ``;``
between values, a decimal comma and, often, the Windows-1252 encoding; a "Unicode
text" export is UTF-16 with tabs. Read as plain UTF-8 with commas such a file
either fails or becomes one column called ``a;b``. :func:`canonical_csv` turns
it into UTF-8 / comma / decimal point once, at the door (dataset upload, batch
file), so everything behind reads one format. A file that already is in that
format is returned as it is, byte for byte.

Every failure is a :class:`NormalizeError` with a code the web app localises.
"""

from __future__ import annotations

import codecs
import io
import re
from pathlib import Path

import pandas as pd

from pycaret_server.datasources.normalize import NormalizeError

_SEPARATORS = (",", ";", "\t", "|")
_CONTROL = re.compile(rb"[\x00-\x08\x0e-\x1a\x1c-\x1f]")
#: ``-3``, ``2,5``, ``1.234,56`` ... and the plain decimal point that rules it out.
_COMMA_NUMBER = re.compile(r"^\s*[+-]?(\d{1,3}(\.\d{3})+|\d+)(,\d+)?\s*$")
_POINT_NUMBER = re.compile(r"^\s*[+-]?\d+\.\d+\s*$")


def _decode(blob: bytes) -> tuple[str, bool]:
    """``(text, is_plain_utf8)``."""
    if blob.startswith((b"\xff\xfe", b"\xfe\xff")):
        try:
            return blob.decode("utf-16"), False
        except UnicodeDecodeError as exc:
            raise _not_text() from exc
    if _CONTROL.search(blob):
        raise _not_text()
    try:
        return blob.decode("utf-8-sig"), True
    except UnicodeDecodeError:
        pass
    try:
        return blob.decode("cp1252"), False
    except UnicodeDecodeError as exc:
        raise _not_text() from exc


def _not_text() -> NormalizeError:
    return NormalizeError(
        "csv_not_text",
        "the file is not a text CSV; save it as CSV (or upload the Excel file) and try again",
    )


def _separator(text: str) -> str:
    """The separator of the header line; a comma unless another one is clearly used."""
    header = re.sub(r'"[^"]*"', "", text.lstrip("\r\n").split("\n", 1)[0])
    counts = {sep: header.count(sep) for sep in _SEPARATORS}
    best = max(_SEPARATORS, key=lambda sep: counts[sep])
    return best if counts[best] > counts[","] else ","


def csv_error(exc: Exception) -> NormalizeError:
    """What is wrong with a CSV, from pandas' own error."""
    msg = str(exc)
    m = re.search(r"Expected (\d+) fields in line (\d+), saw (\d+)", msg)
    if m:
        expected, line, saw = int(m[1]), int(m[2]), int(m[3])
        return NormalizeError(
            "csv_row_has_too_many_values",
            f"line {line} has {saw} values but the header has {expected} columns; "
            "check for commas that need quotes",
            line=line,
            saw=saw,
            expected=expected,
        )
    if "EOF inside string" in msg:
        return NormalizeError(
            "csv_unclosed_quote",
            "a quotation mark is opened and never closed; fix or remove it and try again",
        )
    if "No columns to parse" in msg:
        return NormalizeError(
            "csv_file_empty", "the file is empty; choose a file that has a header row and data"
        )
    return NormalizeError(
        "csv_not_readable",
        "the file could not be read as CSV: use a header row, one line per row and "
        "the same number of values in each line",
    )


def _comma_decimals(column: pd.Series) -> bool:
    values = [v for v in column if v.strip()]
    return (
        any("," in v for v in values)
        and all(_COMMA_NUMBER.match(v) for v in values)
        and not any(_POINT_NUMBER.match(v) and not _COMMA_NUMBER.match(v) for v in values)
    )


def canonical_csv(blob: bytes) -> bytes:
    """``blob`` as UTF-8, comma separated, decimal point.

    Values are rewritten as text, so ``007`` stays ``007``; only a column whose
    every value is a number with a decimal comma is converted.
    """
    text, plain = _decode(blob)
    if not text.strip():
        raise csv_error(ValueError("No columns to parse from file"))
    sep = _separator(text)
    if plain and sep == ",":
        return blob
    try:
        df = pd.read_csv(
            io.StringIO(text), sep=sep, dtype=str, keep_default_na=False, skipinitialspace=False
        )
    except (ValueError, pd.errors.ParserError) as exc:
        raise csv_error(exc) from exc
    if sep != ",":
        for i in range(df.shape[1]):
            column = df.iloc[:, i].astype(str)
            if _comma_decimals(column):
                fixed = column.str.replace(".", "", regex=False).str.replace(",", ".", regex=False)
                df.isetitem(i, fixed)
    return df.to_csv(index=False).encode("utf-8")


def _is_canonical(path: Path) -> bool:
    """True when the file is plain UTF-8 text with a comma header (read in chunks)."""
    decoder = codecs.getincrementaldecoder("utf-8")()
    head = b""
    try:
        with path.open("rb") as fh:
            while chunk := fh.read(1024 * 1024):
                if len(head) < 1024 * 1024:
                    head += chunk
                if _CONTROL.search(chunk):
                    return False
                decoder.decode(chunk)
            decoder.decode(b"", final=True)
    except UnicodeDecodeError:
        return False
    return bool(head.strip()) and _separator(head.decode("utf-8-sig", "replace")) == ","


def canonicalise_file(path: Path) -> bool:
    """Rewrite ``path`` with :func:`canonical_csv`; ``True`` when it changed."""
    if _is_canonical(path):
        return False
    blob = path.read_bytes()
    out = canonical_csv(blob)
    if out is blob:
        return False
    path.write_bytes(out)
    return True


def csv_summary(path: Path) -> tuple[list[str], int]:
    """Column names and row count. Reads every line, so a broken one is found now."""
    from pycaret_server.datasources.tabular_limits import check_table_shape, csv_header_columns

    check_table_shape(0, csv_header_columns(path))
    columns: list[str] = []
    rows = 0
    try:
        with pd.read_csv(path, dtype=str, keep_default_na=False, chunksize=50_000) as reader:
            for chunk in reader:
                columns = [str(c) for c in chunk.columns]
                rows += len(chunk)
    except (ValueError, pd.errors.ParserError) as exc:
        raise csv_error(exc) from exc
    if rows < 1:
        raise NormalizeError(
            "csv_has_no_rows",
            "the file has a header but no data rows; add data and upload it again",
        )
    check_table_shape(rows, len(columns))
    return columns, rows
