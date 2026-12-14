"""Read the files people really have: one table out of CSV, Excel, ODS, JSON, Parquet, Avro, ORC, XML.

Every upload and every link / bucket import goes through here, so a format is added once.
Functions are pure (bytes or a path in, a DataFrame or a dict out) and raise
:class:`~pycaret_server.datasources.normalize.NormalizeError` with a code the web app localises.

Safety: files are untrusted. XML-based formats (ODS, XML) refuse any ``DOCTYPE`` / ``ENTITY``
before parsing, archives are checked against the decompressed-size and entry caps before a
byte is expanded, a compressed stream is inflated with a hard output limit, and tables are
checked with ``check_table_shape`` before pandas builds them.

Conventions: ``header_row`` is 1-based (the row of the file that holds the column names,
counted after ``skip_rows`` rows dropped from the top). The default is row 1.
"""

from __future__ import annotations

import io
import json
import re
import zipfile
import zlib
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from pycaret_server.datasources.normalize import NormalizeError

Source = bytes | Path

#: Formats a file can be read as (``tsv`` is CSV with a tab).
FORMATS: tuple[str, ...] = (
    "csv",
    "tsv",
    "excel",
    "ods",
    "json",
    "jsonl",
    "parquet",
    "avro",
    "orc",
    "xml",
)

_EXT_FORMAT: dict[str, str] = {
    ".csv": "csv",
    ".txt": "csv",
    ".tsv": "tsv",
    ".tab": "tsv",
    ".xlsx": "excel",
    ".xlsm": "excel",
    ".xls": "excel",
    ".ods": "ods",
    ".json": "json",
    ".jsonl": "jsonl",
    ".ndjson": "jsonl",
    ".parquet": "parquet",
    ".pq": "parquet",
    ".avro": "avro",
    ".orc": "orc",
    ".xml": "xml",
}
_XLS_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
_DELIMS = {"comma": ",", "semicolon": ";", "tab": "\t", "pipe": "|", "space": " ", "\\t": "\t"}
_SAMPLE_ROWS = 20
_XML_DANGER = re.compile(rb"<!\s*(?:DOCTYPE|ENTITY)", re.I)


@dataclass(frozen=True)
class FormatGuess:
    format: str | None
    #: ``None``, ``"gzip"`` or ``"zip"`` (an archive that holds the table).
    compression: str | None = None


@dataclass(frozen=True)
class FileOptions:
    sheet_name: str | None = None
    header_row: int = 1
    skip_rows: int = 0
    delimiter: str | None = None
    encoding: str | None = None
    decimal: str | None = None
    member: str | None = None
    record_path: str | None = None
    max_rows: int | None = None

    @classmethod
    def from_mapping(cls, m: dict[str, Any]) -> FileOptions:
        """Options from form fields / stored config; blanks mean "detect"."""

        def text(k: str) -> str | None:
            v = m.get(k)
            return None if v is None or str(v).strip() == "" else str(v).strip()

        def num(k: str, default: int) -> int:
            v = text(k)
            if v is None:
                return default
            try:
                return int(float(v))
            except ValueError as exc:
                raise NormalizeError(
                    "header_row_out_of_range", f"{k} must be a whole number", option=k
                ) from exc

        return cls(
            sheet_name=text("sheet_name"),
            header_row=num("header_row", 1),
            skip_rows=num("skip_rows", 0),
            delimiter=text("delimiter"),
            encoding=text("encoding"),
            decimal=text("decimal"),
            member=text("member"),
            record_path=text("record_path"),
            max_rows=(num("max_rows", 0) or None) if text("max_rows") else None,
        )


# ------------------------------------------------------------------ helpers


def _settings() -> Any:
    from pycaret_server.config import get_settings

    return get_settings()


def _bytes(source: Source) -> bytes:
    return source if isinstance(source, bytes) else Path(source).read_bytes()


def _ext(name: str | None) -> str:
    return Path(name or "").suffix.lower()


def _header_index(opts: FileOptions) -> int:
    """0-based row (from the top of the file) that holds the column names."""
    if opts.header_row < 1 or opts.skip_rows < 0:
        raise NormalizeError(
            "header_row_out_of_range",
            "the header row must be 1 or more",
            header_row=opts.header_row,
        )
    return opts.skip_rows + opts.header_row - 1


def _clean(df: Any) -> Any:
    df = df.dropna(how="all").dropna(axis=1, how="all")
    df.columns = [str(c).strip() for c in df.columns]
    return df


def _finish(df: Any, opts: FileOptions, *, objects: bool) -> Any:
    from pycaret_server.datasources.tabular_limits import check_table_shape

    df = _clean(df.reset_index(drop=True))
    if df.shape[1] == 0 or len(df) == 0:
        raise NormalizeError("file_empty", "the file has no data")
    check_table_shape(len(df), df.shape[1], objects=objects)
    cap = _settings().upload_max_rows
    if len(df) > cap:
        raise NormalizeError(
            "upload_too_many_rows",
            f"the file has more than {cap:,} rows (PYCARET_UPLOAD_MAX_ROWS)",
            cap=cap,
        )
    return df.head(opts.max_rows) if opts.max_rows else df


def _too_large(cap: int) -> Exception:
    from pycaret_server.datasources.tabular_limits import DecompressedTooLarge

    return DecompressedTooLarge(
        f"the file would decompress to more than {cap:,} bytes; split it or ask an "
        "administrator to raise PYCARET_UPLOAD_MAX_DECOMPRESSED_BYTES"
    )


def _inflate(data: bytes, cap: int) -> bytes:
    """Gunzip with a hard output limit (a bomb stops at ``cap``)."""
    try:
        out = zlib.decompressobj(wbits=31).decompress(data, cap + 1)
    except zlib.error as exc:
        raise NormalizeError("compressed_unreadable", "the .gz file is not readable") from exc
    if len(out) > cap:
        raise _too_large(cap)
    return out


def _zip_names(data: bytes) -> list[str] | None:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            return [i.filename for i in zf.infolist()]
    except zipfile.BadZipFile:
        return None


def _zip_kind(names: list[str], filename: str | None) -> str:
    """``excel`` / ``ods`` / ``zip`` (a container) for a ``PK`` file."""
    ext = _ext(filename)
    if ext in (".xlsx", ".xlsm"):
        return "excel"
    if ext == ".ods":
        return "ods"
    if any(n.startswith("xl/") for n in names) and "[Content_Types].xml" in names:
        return "excel"
    if "content.xml" in names and "mimetype" in names:
        return "ods"
    return "zip"


def _zip_members(data: bytes) -> list[str]:
    """Readable data files of a container archive (folders, macOS metadata, unknown types out)."""
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        return [
            i.filename
            for i in zf.infolist()
            if not i.is_dir()
            and not i.filename.startswith("__MACOSX/")
            and not Path(i.filename).name.startswith(".")
            and _ext(i.filename) in _EXT_FORMAT
        ]


def _open_zip_member(data: bytes, member: str | None, cap: int) -> tuple[bytes, str, list[str]]:
    from pycaret_server.datasources.tabular_limits import check_decompressed, zip_uncompressed_size

    check_decompressed(zip_uncompressed_size(data), cap)
    members = _zip_members(data)
    if member:
        if member not in members:
            raise NormalizeError(
                "zip_member_not_found", f"{member!r} is not in the archive", member=member
            )
        chosen = member
    elif len(members) == 1:
        chosen = members[0]
    elif not members:
        raise NormalizeError("zip_member_not_found", "the archive holds no data file")
    else:
        raise NormalizeError(
            "zip_member_required",
            "the archive holds several files; choose one",
            members=", ".join(members[:20]),
        )
    with zipfile.ZipFile(io.BytesIO(data)) as zf, zf.open(chosen) as fh:
        out = fh.read(cap + 1)  # the real size, not the declared one
    if len(out) > cap:
        raise _too_large(cap)
    return out, chosen, members


def detect_format(filename: str | None, head: bytes) -> FormatGuess:
    """Format and compression from the first bytes first, the file name second."""
    ext = _ext(filename)
    if head.startswith(b"\x1f\x8b"):
        inner = _EXT_FORMAT.get(_ext(Path(filename).stem)) if filename else None
        return FormatGuess(inner, "gzip")
    if head.startswith(b"PAR1"):
        return FormatGuess("parquet")
    if head.startswith(b"Obj\x01"):
        return FormatGuess("avro")
    if head.startswith(b"ORC"):
        return FormatGuess("orc")
    if head.startswith(_XLS_MAGIC):
        return FormatGuess("excel")
    if head.startswith(b"PK\x03\x04"):
        if ext in (".xlsx", ".xlsm"):
            return FormatGuess("excel")
        if ext == ".ods":
            return FormatGuess("ods")
        return FormatGuess(None, "zip")  # refined by the content in :func:`unwrap`
    if ext in _EXT_FORMAT:
        return FormatGuess(_EXT_FORMAT[ext])
    stripped = head.lstrip(b"\xef\xbb\xbf \t\r\n")
    if stripped.startswith(b"<"):
        return FormatGuess("xml")
    if stripped[:1] in (b"[", b"{"):
        return FormatGuess("json")
    return FormatGuess("csv")


def unwrap(
    source: Source, filename: str | None, opts: FileOptions, *, fmt: str | None = None
) -> tuple[bytes, str, str | None, list[str]]:
    """``(bytes of the table file, format, compression, archive members)``.

    Peels one ``.gz`` or one ``.zip`` layer. ``fmt`` forces the format of the inner file.
    """
    data = _bytes(source)
    cap = int(_settings().upload_max_decompressed_bytes)
    guess = detect_format(filename, data[:16])
    compression = guess.compression
    members: list[str] = []
    inner_name = filename
    if compression == "gzip":
        data = _inflate(data, cap)
        inner_name = Path(filename or "").stem or None
        inner = detect_format(inner_name, data[:16])
        guess = FormatGuess(inner.format, "gzip") if inner.compression is None else inner
    if data[:4] == b"PK\x03\x04":
        names = _zip_names(data)
        if names is None:
            raise NormalizeError("compressed_unreadable", "the archive is not readable")
        kind = _zip_kind(names, inner_name)
        if kind == "zip":
            data, chosen, members = _open_zip_member(data, opts.member, cap)
            compression = "zip"
            guess = detect_format(chosen, data[:16])
            inner_name = chosen
            if guess.format is None and guess.compression == "zip":
                raise NormalizeError("compressed_unreadable", "nested archives are not supported")
        else:
            guess = FormatGuess(kind, compression)
    forced = bool(fmt and fmt != "auto")
    chosen_fmt = fmt if forced else guess.format
    if chosen_fmt == "csv" and not forced and _ext(inner_name) in (".tsv", ".tab"):
        chosen_fmt = "tsv"
    if chosen_fmt not in FORMATS:
        raise NormalizeError(
            "file_format_unsupported",
            "this file type is not supported; use CSV, TSV, Excel, ODS, JSON, Parquet, Avro, ORC or XML",
        )
    return data, str(chosen_fmt), compression, members


# ---------------------------------------------------------------- readers


def detect_encoding(blob: bytes) -> str:
    if blob.startswith((b"\xff\xfe", b"\xfe\xff")):
        return "utf-16"
    try:
        blob.decode("utf-8-sig")
        return "utf-8"
    except UnicodeDecodeError:
        return "cp1252"


def _delimiter(opt: str | None, text: str, fmt: str) -> str:
    if opt:
        d = _DELIMS.get(opt.lower(), opt)
        if len(d) != 1:
            raise NormalizeError("delimiter_unreadable", "the delimiter must be one character")
        return d
    if fmt == "tsv":
        return "\t"
    from pycaret_server.datasources.csv_text import _separator

    return _separator(text)


def _comma_decimal_columns(text: str, sep: str) -> bool:
    import pandas as pd

    from pycaret_server.datasources.csv_text import _comma_decimals

    try:
        probe = pd.read_csv(
            io.StringIO(text), sep=sep, dtype=str, keep_default_na=False, nrows=500
        )
    except (ValueError, pd.errors.ParserError):
        return False
    return any(_comma_decimals(probe.iloc[:, i].astype(str)) for i in range(probe.shape[1]))


def _read_delimited(data: bytes, fmt: str, opts: FileOptions) -> Any:
    import pandas as pd

    from pycaret_server.datasources.csv_text import _decode
    from pycaret_server.datasources.tabular_limits import check_table_shape

    if opts.encoding:
        try:
            text = data.decode(opts.encoding).lstrip("﻿")
        except (UnicodeDecodeError, LookupError) as exc:
            raise NormalizeError(
                "encoding_unreadable", "the file cannot be read with that encoding"
            ) from exc
    else:
        text, _plain = _decode(data)
    if not text.strip():
        raise NormalizeError("file_empty", "the file has no data")
    sep = _delimiter(opts.delimiter, text, fmt)
    hdr = _header_index(opts)
    if hdr and len(text.splitlines()) <= hdr:
        raise NormalizeError(
            "header_row_out_of_range",
            "the header row is past the end of the file",
            header_row=opts.header_row,
        )
    first = text.lstrip("\r\n").split("\n", 1)[0]
    check_table_shape(0, first.count(sep) + 1)
    decimal = opts.decimal
    if decimal is None and sep != ",":
        decimal = "," if _comma_decimal_columns(text, sep) else "."
    kw: dict[str, Any] = {"sep": sep, "header": hdr, "decimal": decimal or "."}
    if opts.max_rows:
        kw["nrows"] = opts.max_rows
    try:
        return pd.read_csv(io.StringIO(text), **kw)
    except pd.errors.EmptyDataError as exc:
        raise NormalizeError(
            "header_row_out_of_range",
            "the header row is past the end of the file",
            header_row=opts.header_row,
        ) from exc
    except (ValueError, pd.errors.ParserError) as exc:
        raise NormalizeError(
            "delimiter_unreadable",
            "the file could not be read as delimited text; check the delimiter and the header row",
        ) from exc


def _excel_header(raw: Any, opts: FileOptions) -> Any:
    """Promote row ``header_row`` of a header-less frame to column names."""
    hdr = _header_index(opts)
    if hdr >= len(raw):
        raise NormalizeError(
            "header_row_out_of_range",
            "the header row is past the end of the sheet",
            header_row=opts.header_row,
        )
    names = []
    for i, v in enumerate(raw.iloc[hdr].tolist()):
        text = "" if v is None or str(v) in ("nan", "NaT") else str(v).strip()
        names.append(text or f"column_{i + 1}")
    seen: dict[str, int] = {}
    cols = []
    for n in names:
        seen[n] = seen.get(n, 0) + 1
        cols.append(n if seen[n] == 1 else f"{n}.{seen[n] - 1}")
    out = raw.iloc[hdr + 1 :].copy()
    out.columns = cols
    return out


def _read_excel(data: bytes, opts: FileOptions) -> Any:
    import pandas as pd

    from pycaret_server.datasources.tabular_limits import check_decompressed, zip_uncompressed_size

    legacy = data.startswith(_XLS_MAGIC)
    if legacy:
        try:
            import xlrd  # noqa: F401
        except ImportError as exc:
            raise NormalizeError(
                "xls_needs_xlrd",
                "legacy .xls needs the optional 'xlrd' package "
                "(pip install pycaret-server[excel-legacy]); or save the file as .xlsx",
            ) from exc
        engine = "xlrd"
    else:
        check_decompressed(
            zip_uncompressed_size(data), int(_settings().upload_max_decompressed_bytes)
        )
        engine = "openpyxl"
    try:
        xls = pd.ExcelFile(io.BytesIO(data), engine=engine)
    except Exception as exc:  # noqa: BLE001
        if legacy:
            raise NormalizeError("xls_unreadable", "the file is not a readable Excel workbook") from exc
        raise NormalizeError("excel_corrupt", "the file is not a readable Excel workbook") from exc
    with xls:
        names = [str(n) for n in xls.sheet_names]
        sheet = opts.sheet_name or names[0]
        if sheet not in names:
            raise NormalizeError(
                "excel_sheet_not_found", f"sheet {sheet!r} not found in the workbook", sheet=sheet
            )
        nrows = (opts.max_rows + _header_index(opts) + 1) if opts.max_rows else None
        raw = xls.parse(sheet, header=None, nrows=nrows)
    return _excel_header(raw, opts)


_NS = {
    "office": "urn:oasis:names:tc:opendocument:xmlns:office:1.0",
    "table": "urn:oasis:names:tc:opendocument:xmlns:table:1.0",
    "text": "urn:oasis:names:tc:opendocument:xmlns:text:1.0",
}
_MAX_REPEAT = 1000


def _q(prefix: str, name: str) -> str:
    return f"{{{_NS[prefix]}}}{name}"


def _check_xml_safe(data: bytes) -> None:
    if _XML_DANGER.search(data):
        raise NormalizeError(
            "xml_unreadable", "XML with a DOCTYPE or ENTITY declaration is not accepted"
        )


def _ods_cell(c: Any) -> Any:
    vt = c.get(_q("office", "value-type"))
    if vt in ("float", "percentage", "currency"):
        return float(c.get(_q("office", "value"), "nan"))
    if vt == "date":
        return c.get(_q("office", "date-value"))
    if vt == "time":
        return c.get(_q("office", "time-value"))
    if vt == "boolean":
        return c.get(_q("office", "boolean-value")) == "true"
    if vt == "string":
        return c.get(_q("office", "string-value")) or "\n".join(
            "".join(p.itertext()) for p in c.findall(_q("text", "p"))
        )
    return None


def _ods_sheets(data: bytes) -> dict[str, list[list[Any]]]:
    """Sheets of an ODS file as lists of rows (trailing blank cells and rows trimmed)."""
    import xml.etree.ElementTree as ET

    from pycaret_server.datasources.tabular_limits import check_decompressed, zip_uncompressed_size

    cap = int(_settings().upload_max_decompressed_bytes)
    check_decompressed(zip_uncompressed_size(data), cap)
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as zf, zf.open("content.xml") as fh:
            xml = fh.read(cap + 1)
    except (KeyError, zipfile.BadZipFile) as exc:
        raise NormalizeError("ods_unreadable", "the file is not a readable ODS spreadsheet") from exc
    if len(xml) > cap:
        raise NormalizeError("ods_unreadable", "the spreadsheet is too large to read")
    _check_xml_safe(xml)
    sheets: dict[str, list[list[Any]]] = {}
    try:
        for _ev, el in ET.iterparse(io.BytesIO(xml), events=("end",)):
            if el.tag != _q("table", "table"):
                continue
            rows: list[list[Any]] = []
            for row in el.iter(_q("table", "table-row")):
                rep = int(row.get(_q("table", "number-rows-repeated"), "1") or 1)
                cells: list[Any] = []
                for c in row:
                    if c.tag not in (_q("table", "table-cell"), _q("table", "covered-table-cell")):
                        continue
                    crep = int(c.get(_q("table", "number-columns-repeated"), "1") or 1)
                    val = _ods_cell(c)
                    if val is None:
                        crep = min(crep, 1)
                    elif crep > _MAX_REPEAT:
                        raise NormalizeError(
                            "ods_unreadable", "the spreadsheet repeats a cell too many times"
                        )
                    cells.extend([val] * crep)
                while cells and cells[-1] is None:
                    cells.pop()
                for _ in range(min(rep, 1 if not cells else _MAX_REPEAT)):
                    rows.append(list(cells))
            while rows and not rows[-1]:
                rows.pop()
            sheets[str(el.get(_q("table", "name")) or f"Sheet{len(sheets) + 1}")] = rows
            el.clear()
    except ET.ParseError as exc:
        raise NormalizeError("ods_unreadable", "the file is not a readable ODS spreadsheet") from exc
    return sheets


def _read_ods(data: bytes, opts: FileOptions) -> Any:
    import pandas as pd

    from pycaret_server.datasources.tabular_limits import check_table_shape

    sheets = _ods_sheets(data)
    if not sheets:
        raise NormalizeError("file_empty", "the spreadsheet has no sheets")
    sheet = opts.sheet_name or next(iter(sheets))
    if sheet not in sheets:
        raise NormalizeError(
            "excel_sheet_not_found", f"sheet {sheet!r} not found in the workbook", sheet=sheet
        )
    rows = sheets[sheet]
    width = max((len(r) for r in rows), default=0)
    check_table_shape(len(rows), width, objects=True)
    if not rows:
        raise NormalizeError("file_empty", f"sheet {sheet!r} has no data", sheet=sheet)
    raw = pd.DataFrame([r + [None] * (width - len(r)) for r in rows])
    return _excel_header(raw, opts)


def _records(value: Any, record_path: str | None) -> list[Any]:
    if record_path:
        for part in record_path.split("."):
            if isinstance(value, dict) and part in value:
                value = value[part]
            else:
                raise NormalizeError(
                    "json_unreadable",
                    f"record path {record_path!r} was not found",
                    record_path=record_path,
                )
    if isinstance(value, dict):
        lists = [v for v in value.values() if isinstance(v, list)]
        value = lists[0] if len(lists) == 1 else [value]
    if not isinstance(value, list) or not all(isinstance(r, dict) for r in value):
        raise NormalizeError("json_unreadable", "the JSON must be a list of records (objects)")
    return value


def _normalize_records(records: list[dict[str, Any]]) -> Any:
    import pandas as pd

    from pycaret_server.datasources.normalize import _flat_keys
    from pycaret_server.datasources.tabular_limits import check_table_shape

    keys: set[str] = set()
    for r in records:
        keys.update(_flat_keys(r))
        check_table_shape(len(records), len(keys), objects=True)
    return pd.json_normalize(records)


def _read_json(data: bytes, fmt: str, opts: FileOptions) -> Any:
    text = data.decode(opts.encoding or "utf-8-sig", errors="replace").strip()
    if not text:
        raise NormalizeError("file_empty", "the file has no data")
    loaded: Any
    try:
        if fmt == "jsonl":
            raise ValueError("jsonl")
        loaded = json.loads(text)
    except ValueError:
        try:
            loaded = [json.loads(line) for line in text.splitlines() if line.strip()]
        except ValueError as exc:
            raise NormalizeError(
                "json_unreadable", "the file is not valid JSON or JSON Lines"
            ) from exc
    return _normalize_records(_records(loaded, opts.record_path))


def _read_avro(data: bytes, opts: FileOptions) -> Any:
    try:
        import fastavro
    except ImportError as exc:
        raise NormalizeError(
            "avro_unreadable",
            "Avro needs the optional 'fastavro' package (pip install pycaret-server[avro])",
        ) from exc
    cap = int(_settings().upload_max_rows)
    records: list[dict[str, Any]] = []
    try:
        for rec in fastavro.reader(io.BytesIO(data)):
            records.append(rec if isinstance(rec, dict) else {"value": rec})
            if len(records) > cap or (opts.max_rows and len(records) >= opts.max_rows):
                break
    except Exception as exc:  # noqa: BLE001
        raise NormalizeError("avro_unreadable", "the file is not a readable Avro file") from exc
    return _normalize_records(records)


def _read_orc(data: bytes) -> Any:
    from pycaret_server.datasources.tabular_limits import check_table_shape

    try:
        import pyarrow.orc as orc

        table = orc.ORCFile(io.BytesIO(data)).read()
    except Exception as exc:  # noqa: BLE001
        raise NormalizeError("orc_unreadable", "the file is not a readable ORC file") from exc
    check_table_shape(table.num_rows, table.num_columns)
    return table.to_pandas()


def _read_parquet(data: bytes) -> Any:
    import pandas as pd

    from pycaret_server.datasources.tabular_limits import (
        check_decompressed,
        check_table_shape,
        parquet_info,
    )

    try:
        info = parquet_info(data)
        check_table_shape(info.rows, len(info.columns))
        check_decompressed(info.uncompressed_bytes, int(_settings().upload_max_decompressed_bytes))
        return pd.read_parquet(io.BytesIO(data))
    except (ValueError, OSError, TypeError) as exc:
        if type(exc).__name__ == "TableTooLarge" or type(exc).__name__ == "DecompressedTooLarge":
            raise
        raise NormalizeError(
            "parquet_unreadable", "the file is not a readable Parquet file"
        ) from exc


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _xml_row(rec: Any) -> dict[str, Any]:
    row: dict[str, Any] = {}

    def put(k: str, v: str) -> None:
        row[k] = f"{row[k]}; {v}" if k in row else v

    for k, v in rec.attrib.items():
        put(_local(k), v)
    text = (rec.text or "").strip()
    if text and not len(rec):
        put(_local(rec.tag), text)
    for child in rec:
        name = _local(child.tag)
        for k, v in child.attrib.items():
            put(f"{name}.{_local(k)}", v)
        if len(child):
            for sub in child:
                sname = f"{name}.{_local(sub.tag)}"
                t = (sub.text or "").strip()
                if t or not len(sub):
                    put(sname, t)
                for k, v in sub.attrib.items():
                    put(f"{sname}.{_local(k)}", v)
        else:
            put(name, (child.text or "").strip())
    return row


def _xml_records(root: Any, record_path: str | None) -> list[Any]:
    if record_path:
        parts = [p for p in record_path.split(".") if p]
        nodes = [root]
        if parts and _local(root.tag) == parts[0]:
            parts = parts[1:]
        for p in parts:
            nodes = [c for n in nodes for c in n if _local(c.tag) == p]
        if not nodes:
            raise NormalizeError(
                "xml_unreadable",
                f"record path {record_path!r} was not found",
                record_path=record_path,
            )
        return nodes
    node = root
    for _ in range(3):
        counts: dict[str, int] = {}
        for c in node:
            counts[_local(c.tag)] = counts.get(_local(c.tag), 0) + 1
        if not counts:
            break
        tag, n = max(counts.items(), key=lambda kv: kv[1])
        if n >= 2:
            return [c for c in node if _local(c.tag) == tag]
        if len(counts) == 1:
            node = next(iter(node))
            continue
        break
    return list(node) or [node]


def _read_xml(data: bytes, opts: FileOptions) -> Any:
    import xml.etree.ElementTree as ET

    import pandas as pd

    from pycaret_server.datasources.tabular_limits import check_table_shape

    _check_xml_safe(data)
    try:
        root = ET.fromstring(data)
    except ET.ParseError as exc:
        raise NormalizeError("xml_unreadable", "the file is not valid XML") from exc
    rows = [_xml_row(r) for r in _xml_records(root, opts.record_path)]
    cols: dict[str, None] = {}
    for r in rows:
        cols.update(dict.fromkeys(r))
        check_table_shape(len(rows), len(cols), objects=True)
    return pd.DataFrame(rows, columns=list(cols))


def read_table(
    source: Source,
    fmt: str | None = None,
    options: FileOptions | None = None,
    *,
    filename: str | None = None,
) -> Any:
    """One table as a cleaned DataFrame. ``fmt`` ``None`` / ``auto`` detects it from the bytes."""
    opts = options or FileOptions()
    data, chosen, _comp, _members = unwrap(source, filename, opts, fmt=fmt)
    objects = True
    if chosen in ("csv", "tsv"):
        df, objects = _read_delimited(data, chosen, opts), False
    elif chosen == "excel":
        df = _read_excel(data, opts)
    elif chosen == "ods":
        df = _read_ods(data, opts)
    elif chosen in ("json", "jsonl"):
        df = _read_json(data, chosen, opts)
    elif chosen == "parquet":
        df, objects = _read_parquet(data), False
    elif chosen == "avro":
        df = _read_avro(data, opts)
    elif chosen == "orc":
        df, objects = _read_orc(data), False
    else:
        df = _read_xml(data, opts)
    return _finish(df, opts, objects=objects)


# ---------------------------------------------------------------- inspect


def _sheet_infos(data: bytes, fmt: str) -> list[dict[str, Any]]:
    import pandas as pd

    if fmt == "ods":
        return [
            {
                "name": name,
                "rows": max(0, len(rows) - 1),
                "columns": max((len(r) for r in rows), default=0),
            }
            for name, rows in _ods_sheets(data).items()
        ]
    legacy = data.startswith(_XLS_MAGIC)
    if legacy:
        try:
            import xlrd  # noqa: F401
        except ImportError:
            return []
    out: list[dict[str, Any]] = []
    try:
        with pd.ExcelFile(io.BytesIO(data), engine="xlrd" if legacy else "openpyxl") as xls:
            for name in xls.sheet_names:
                df = xls.parse(name, header=None).dropna(how="all").dropna(axis=1, how="all")
                out.append(
                    {"name": str(name), "rows": max(0, len(df) - 1), "columns": int(df.shape[1])}
                )
    except Exception as exc:  # noqa: BLE001
        raise NormalizeError("excel_corrupt", "the file is not a readable Excel workbook") from exc
    return out


def inspect(
    source: Source,
    filename: str | None = None,
    options: FileOptions | None = None,
    *,
    fmt: str | None = None,
) -> dict[str, Any]:
    """What a file holds, without storing it: format, sheets, detected CSV settings, a sample."""
    from pycaret_server.datasources._sql_common import jsonable

    opts = options or FileOptions()
    data, chosen, compression, members = unwrap(source, filename, opts, fmt=fmt)
    detected: dict[str, Any] = {"header_row": opts.header_row}
    sheets: list[dict[str, Any]] = []
    if chosen in ("csv", "tsv"):
        from pycaret_server.datasources.csv_text import _decode

        head = data[:1_000_000]
        if opts.encoding:
            text = head.decode(opts.encoding, errors="replace")
        else:
            text, _ = _decode(head)
        sep = opts.delimiter and _delimiter(opts.delimiter, text, chosen) or _delimiter(
            None, text, chosen
        )
        decimal = opts.decimal or ("," if sep != "," and _comma_decimal_columns(text, sep) else ".")
        detected.update(
            delimiter=sep, encoding=opts.encoding or detect_encoding(head), decimal=decimal
        )
        opts = replace(opts, delimiter=sep, decimal=decimal)
    elif chosen in ("excel", "ods"):
        sheets = _sheet_infos(data, chosen)
    df = read_table(data, chosen, replace(opts, max_rows=opts.max_rows or _SAMPLE_ROWS * 5))
    return {
        "format": chosen,
        "compression": compression,
        "members": members,
        "sheets": sheets,
        "detected": detected,
        "columns": [{"name": str(c), "dtype": str(df[c].dtype)} for c in df.columns],
        "sample_rows": [
            {str(k): jsonable(v) for k, v in row.items()}
            for row in df.head(_SAMPLE_ROWS).to_dict(orient="records")
        ],
    }
