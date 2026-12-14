"""Object-storage data sources: S3 (and S3-compatible), Google Cloud Storage, Azure Blob / ADLS Gen2.

One driver class per kind, one implementation (:class:`ObjectStorageDriver`) over the small
:class:`~pycaret_server.datasources.object_backends.ObjectBackend` interface.

Config (all keys are plain; credentials live in the linked secret):

``bucket`` (``container`` on Azure)
    The bucket. ``account`` (Azure), ``provider`` / ``region`` / ``endpoint_url`` / ``account_id`` (S3),
    ``project_id`` (GCS), ``role_arn`` + ``external_id`` (S3 cross-account), see ``object_backends``.
``prefix``
    Default folder of the connection (browsing starts here).
``target_path``
    The file or folder a data source reads (bucket-relative key). Falls back to ``prefix``.
``format``
    ``auto`` (from the extension; for a folder the most common one), ``csv``, ``parquet``, ``json``,
    ``jsonl``, ``excel`` or ``delta`` (a Delta Lake table folder, ``version`` optional).
``sheet_name``, ``delimiter``
    Excel sheet; CSV delimiter (default comma, tab for ``.tsv``).
``hive_partitioning``
    Default true: ``key=value`` folders become columns.
``allow_write`` / ``write_prefix``
    Opt-in for exporting files *to* the bucket (batch outputs, model exports).

A folder is read recursively: every file of the chosen format is read and the tables are stacked
(columns that only some files have are filled with missing values). Hidden files (``_``, ``.``
prefixes such as ``_SUCCESS`` and ``_delta_log``), empty files and other formats are skipped.
Caps: ``object_max_files``, ``object_max_bytes`` (and the account's import cap, stamped as
``_byte_cap``), and the same table-shape limits as uploads.
"""

from __future__ import annotations

import io
import json
import re
import zlib
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import unquote

from pycaret_server.datasources import connect_errors as ce
from pycaret_server.datasources.base import (
    DatasourceDriver,
    ProbedConnection,
    SchemaDescription,
)
from pycaret_server.datasources.object_backends import (
    ObjectBackend,
    ObjectInfo,
    build_backend,
)
from pycaret_server.datasources.object_errors import IntegrationError, ObjectTooLargeError
from pycaret_server.datasources.type_mapping import normalise_frame

# extension (longest first) -> (format, gzip?)
_EXTENSIONS: tuple[tuple[str, str, bool], ...] = (
    (".csv.gz", "csv", True),
    (".tsv.gz", "tsv", True),
    (".json.gz", "json", True),
    (".jsonl.gz", "jsonl", True),
    (".ndjson.gz", "jsonl", True),
    (".csv", "csv", False),
    (".tsv", "tsv", False),
    (".parquet", "parquet", False),
    (".pq", "parquet", False),
    (".jsonl", "jsonl", False),
    (".ndjson", "jsonl", False),
    (".json", "json", False),
    (".xlsx", "excel", False),
    (".xlsm", "excel", False),
    (".xls", "excel", False),
    # w1-connectors: more formats, read by ``connectors.formats``.
    (".avro", "avro", False),
    (".orc", "orc", False),
    (".xml", "xml", False),
    (".ods", "ods", False),
)
FORMATS = ("auto", "csv", "parquet", "json", "jsonl", "excel", "delta", "avro", "orc", "xml", "ods")
_FORMATS_OPTIONS = ("encoding", "decimal", "header_row", "skip_rows", "record_path")
CONTENT_TYPES = {
    "csv": "text/csv",
    "parquet": "application/vnd.apache.parquet",
    "json": "application/json",
    "jsonl": "application/x-ndjson",
    "excel": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
}


def detect_format(key: str) -> tuple[str, bool] | None:
    """``(format, gzipped)`` of an object name, ``None`` when it is not a readable table."""
    low = key.lower()
    for ext, fmt, gz in _EXTENSIONS:
        if low.endswith(ext):
            return fmt, gz
    return None


def _group(key: str) -> str | None:
    """The format family of an object name (``tsv`` reads as ``csv``)."""
    found = detect_format(key)
    if found is None:
        return None
    return "csv" if found[0] == "tsv" else found[0]


def clean_path(value: Any, *, bucket: str | None = None) -> str:
    """A bucket-relative key / prefix: no scheme, no leading slash, no ``..`` or control characters."""
    text = str(value or "").strip()
    m = re.match(r"^(?:s3|gs|gcs|abfss?|wasbs?)://([^/@]+)(?:@[^/]+)?/?(.*)$", text)
    if m:
        if bucket and m.group(1) != bucket:
            raise IntegrationError(
                ce.INVALID_CONFIG, "The path names a different bucket than the connection.", detail=True
            )
        text = m.group(2)
    text = text.lstrip("/")
    if any(ord(c) < 32 or ord(c) == 127 for c in text) or any(
        seg == ".." for seg in text.split("/")
    ):
        raise IntegrationError(
            ce.INVALID_CONFIG, "The path must not contain '..' or control characters.", detail=True
        )
    return text


def _bucket_of(config: dict[str, Any]) -> str | None:
    return str(config.get("bucket") or config.get("container") or "") or None


def effective_path(config: dict[str, Any]) -> str:
    return clean_path(config.get("target_path") or config.get("prefix") or "", bucket=_bucket_of(config))


def _settings() -> Any:
    from pycaret_server.config import get_settings

    return get_settings()


def byte_cap(config: dict[str, Any]) -> int:
    """Most bytes one read may bring in: the server cap, lowered by the account's import cap."""
    cap = int(_settings().object_max_bytes)
    stamped = config.get("_byte_cap")
    if isinstance(stamped, int) and stamped > 0:
        cap = min(cap, stamped)
    return cap


# --------------------------------------------------------------------- targets


@dataclass
class Target:
    mode: str  # "file" | "folder" | "delta"
    path: str
    fmt: str = "csv"
    files: list[ObjectInfo] = field(default_factory=list)

    @property
    def total_bytes(self) -> int:
        return sum(f.size or 0 for f in self.files)


def _is_hidden(key: str, root: str) -> bool:
    rel = key[len(root) :] if root and key.startswith(root) else key
    return any(seg.startswith(("_", ".")) for seg in rel.split("/") if seg)


def resolve_target(backend: ObjectBackend, config: dict[str, Any]) -> Target:
    """What the connection's path points at (one file, a folder of files, a Delta table)."""
    path = effective_path(config)
    wanted = str(config.get("format") or "auto").lower()
    if wanted not in FORMATS:
        raise IntegrationError(
            ce.INVALID_CONFIG, f"The format must be one of {', '.join(FORMATS)}.", detail=True
        )
    if wanted == "delta":
        root = path.rstrip("/") + "/" if path else ""
        log = backend.list(root + "_delta_log/", limit=1, delimiter=False)
        if not log.objects:
            raise IntegrationError(
                ce.OBJECT_NOT_FOUND,
                "No Delta table found at this path (there is no _delta_log folder).",
                detail=True,
            )
        return Target("delta", root.rstrip("/"), "delta")
    if path and not path.endswith("/"):
        kind = detect_format(path)
        if kind is not None and wanted in ("auto", _group(path)):
            fmt, _gz = kind
            try:
                size = backend.size(path)
            except IntegrationError as exc:
                if exc.code != ce.OBJECT_NOT_FOUND:
                    raise
            else:
                return Target("file", path, fmt, [ObjectInfo(path, size)])
        elif kind is None and wanted != "auto":
            # A file with an unusual name, read as the declared format.
            try:
                size = backend.size(path)
            except IntegrationError as exc:
                if exc.code != ce.OBJECT_NOT_FOUND:
                    raise
            else:
                return Target("file", path, wanted, [ObjectInfo(path, size)])
    root = path.rstrip("/") + "/" if path else ""
    s = _settings()
    found: list[ObjectInfo] = []
    for obj in backend.walk(root):
        if obj.key.endswith("/") or not obj.size or _is_hidden(obj.key, root):
            continue
        if detect_format(obj.key) is None:
            continue
        found.append(obj)
        if len(found) > s.object_max_files * 4:  # enough to see what dominates, then stop
            break
    if not found:
        raise IntegrationError(
            ce.OBJECT_NOT_FOUND,
            "No readable files (CSV, Parquet, JSON, JSON Lines or Excel) found at this path.",
            detail=True,
        )
    if wanted == "auto":
        counts: dict[str, int] = {}
        for o in found:
            g = _group(o.key) or ""
            counts[g] = counts.get(g, 0) + 1
        wanted = max(sorted(counts), key=lambda k: counts[k])
    files = [o for o in found if _group(o.key) == wanted]
    if not files:
        raise IntegrationError(
            ce.OBJECT_NOT_FOUND, f"No {wanted} files found at this path.", detail=True
        )
    if len(files) > s.object_max_files:
        raise IntegrationError(
            ce.INVALID_CONFIG,
            f"This folder holds more than {s.object_max_files} {wanted} files. Pick a "
            "sub-folder (for example one partition) or ask the operator to raise "
            "PYCARET_OBJECT_MAX_FILES.",
            detail=True,
        )
    return Target("folder", root.rstrip("/"), wanted, files)


# ------------------------------------------------------------------- parsing


def _gunzip_capped(data: bytes, cap: int) -> bytes:
    out = zlib.decompressobj(wbits=31).decompress(data, cap + 1)
    if len(out) > cap:
        raise ObjectTooLargeError(f"The file expands to more than {cap:,} bytes when decompressed.")
    return out


def _partial_gunzip(data: bytes, limit: int) -> bytes:
    """The start of a truncated gzip stream (for a preview)."""
    try:
        return zlib.decompressobj(wbits=31).decompress(data, limit)
    except zlib.error:
        return b""


def parse_bytes(
    data: bytes,
    fmt: str,
    *,
    gz: bool = False,
    config: dict[str, Any] | None = None,
    nrows: int | None = None,
) -> Any:
    """One object's bytes as a DataFrame (limits checked before the expensive parse)."""
    import pandas as pd

    from pycaret_server.datasources.tabular_limits import (
        check_decompressed,
        check_table_shape,
        csv_header_columns,
        parquet_info,
        zip_uncompressed_size,
    )

    config = config or {}
    s = _settings()
    if gz:
        data = _gunzip_capped(data, int(s.upload_max_decompressed_bytes))
    row_cap = int(s.upload_max_rows)
    if fmt in ("avro", "orc", "xml", "ods") or (
        fmt in ("csv", "tsv", "excel") and any(config.get(k) not in (None, "") for k in _FORMATS_OPTIONS)
    ):
        return _parse_with_formats(data, fmt, config, nrows)
    if fmt in ("csv", "tsv"):
        check_table_shape(0, csv_header_columns(data))
        sep = str(config.get("delimiter") or ("\t" if fmt == "tsv" else ","))
        df = pd.read_csv(io.BytesIO(data), sep=sep, nrows=nrows if nrows is not None else row_cap + 1)
        if nrows is None and len(df) > row_cap:
            raise ObjectTooLargeError(
                f"The data has more than {row_cap:,} rows (PYCARET_UPLOAD_MAX_ROWS)."
            )
        return df
    if fmt == "parquet":
        info = parquet_info(data)
        check_table_shape(info.rows, len(info.columns))
        check_decompressed(info.uncompressed_bytes, int(s.upload_max_decompressed_bytes))
        df = pd.read_parquet(io.BytesIO(data))
        return df.head(nrows) if nrows is not None else df
    if fmt in ("json", "jsonl"):
        if len(data) > int(s.url_import_max_json_bytes) * 16:
            raise ObjectTooLargeError(
                "This JSON file is too large to read as a table. Use CSV or Parquet."
            )
        if fmt == "jsonl":
            rows: Any = []
            for line in data.decode("utf-8", "replace").splitlines():
                if line.strip():
                    rows.append(json.loads(line))
                    if nrows is not None and len(rows) >= nrows:
                        break
        else:
            rows = json.loads(data.decode("utf-8", "replace"))
            if isinstance(rows, dict):
                lists = [v for v in rows.values() if isinstance(v, list)]
                rows = lists[0] if len(lists) == 1 else [rows]
        df = pd.json_normalize(rows) if isinstance(rows, list) else pd.DataFrame([rows])
        check_table_shape(len(df), df.shape[1], objects=True)
        return df.head(nrows) if nrows is not None else df
    if fmt == "excel":
        check_decompressed(zip_uncompressed_size(data), int(s.upload_max_decompressed_bytes))
        sheet = config.get("sheet_name")
        df = pd.read_excel(io.BytesIO(data), sheet_name=sheet if sheet not in ("", None) else 0)
        check_table_shape(len(df), df.shape[1], objects=True)
        return df.head(nrows) if nrows is not None else df
    raise IntegrationError(ce.INVALID_CONFIG, f"Cannot read the format {fmt!r}.", detail=True)


def _parse_with_formats(data: bytes, fmt: str, config: dict[str, Any], nrows: int | None) -> Any:
    """Formats the pandas shortcuts above do not cover, with the reader's file options."""
    from dataclasses import replace

    from pycaret_server.connectors import formats
    from pycaret_server.datasources.normalize import NormalizeError

    opts = formats.FileOptions.from_mapping(config)
    if nrows is not None:
        opts = replace(opts, max_rows=nrows)
    try:
        return formats.read_table(data, fmt, opts)
    except NormalizeError as exc:
        raise IntegrationError(ce.INVALID_CONFIG, exc.message, detail=True) from exc


def _hive_columns(key: str, root: str) -> dict[str, str]:
    rel = key[len(root) :].lstrip("/") if root and key.startswith(root) else key
    out: dict[str, str] = {}
    for seg in rel.split("/")[:-1]:
        if "=" in seg:
            k, v = seg.split("=", 1)
            if k and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", k):
                out[k] = unquote(v)
    return out


def _add_partitions(df: Any, parts: dict[str, str]) -> Any:
    import pandas as pd

    for k, v in parts.items():
        if k in df.columns:
            continue
        if v in ("__HIVE_DEFAULT_PARTITION__", ""):
            df[k] = pd.Series([None] * len(df), index=df.index, dtype="object")
        elif re.fullmatch(r"-?\d+(\.\d+)?", v):
            df[k] = pd.to_numeric(pd.Series([v] * len(df), index=df.index))
        else:
            df[k] = pd.Series([v] * len(df), index=df.index, dtype="object")
    return df


def _partitioning(config: dict[str, Any]) -> bool:
    return config.get("hive_partitioning", True) not in (False, "false", "0", 0)


# ------------------------------------------------------------------ range file


class RangeFile(io.RawIOBase):
    """A read-only seekable view over an object, fetched in blocks (for Parquet footers)."""

    BLOCK = 1024 * 1024

    def __init__(self, backend: ObjectBackend, key: str, size: int) -> None:
        super().__init__()
        self._b, self._k, self._size = backend, key, size
        self._pos = 0
        self._cache: dict[int, bytes] = {}
        self.fetched = 0

    def readable(self) -> bool:
        return True

    def seekable(self) -> bool:
        return True

    def tell(self) -> int:
        return self._pos

    def seek(self, offset: int, whence: int = 0) -> int:
        if whence == 0:
            self._pos = offset
        elif whence == 1:
            self._pos += offset
        else:
            self._pos = self._size + offset
        self._pos = max(0, self._pos)
        return self._pos

    def _block(self, n: int) -> bytes:
        if n not in self._cache:
            data = self._b.read(self._k, n * self.BLOCK, self.BLOCK)
            self.fetched += len(data)
            self._cache[n] = data
        return self._cache[n]

    def read(self, size: int = -1) -> bytes:
        if self._pos >= self._size:
            return b""
        end = self._size if size is None or size < 0 else min(self._size, self._pos + size)
        out = bytearray()
        pos = self._pos
        while pos < end:
            n = pos // self.BLOCK
            blk = self._block(n)
            start = pos - n * self.BLOCK
            take = blk[start : start + (end - pos)]
            if not take:
                break
            out += take
            pos += len(take)
        self._pos = pos
        return bytes(out)

    def readinto(self, b: Any) -> int:
        data = self.read(len(b))
        b[: len(data)] = data
        return len(data)


# ----------------------------------------------------------------- reading


def _read_object(backend: ObjectBackend, info: ObjectInfo, cap: int) -> bytes:
    if info.size is not None and info.size > cap:
        raise ObjectTooLargeError(
            f"The data is larger than the {cap:,}-byte limit for one read. Pick a "
            "smaller path or ask the operator to raise PYCARET_OBJECT_MAX_BYTES."
        )
    return backend.read(info.key)


def read_frame(backend: ObjectBackend, config: dict[str, Any], target: Target | None = None) -> Any:
    """Every table of the target stacked into one DataFrame (complete, capped)."""
    import pandas as pd

    target = target or resolve_target(backend, config)
    if target.mode == "delta":
        return normalise_frame(_read_delta(config, target, None))
    cap = byte_cap(config)
    if target.total_bytes > cap:
        raise ObjectTooLargeError(
            f"The data is {target.total_bytes:,} bytes, more than the {cap:,}-byte limit for one "
            "read. Pick a smaller path (for example one partition) or ask the operator to raise "
            "PYCARET_OBJECT_MAX_BYTES."
        )
    frames = []
    rows = 0
    row_cap = int(_settings().upload_max_rows)
    root = target.path + "/" if target.path else ""
    for info in target.files:
        fmt, gz = detect_format(info.key) or (target.fmt, False)
        df = parse_bytes(_read_object(backend, info, cap), fmt, gz=gz, config=config)
        if _partitioning(config) and target.mode == "folder":
            df = _add_partitions(df, _hive_columns(info.key, root))
        rows += len(df)
        if rows > row_cap:
            raise ObjectTooLargeError(
                f"The data has more than {row_cap:,} rows (PYCARET_UPLOAD_MAX_ROWS); pick a "
                "smaller folder."
            )
        frames.append(df)
    out = frames[0] if len(frames) == 1 else pd.concat(frames, ignore_index=True, sort=False)
    return normalise_frame(out)


# ------------------------------------------------------------------- delta


def _delta_options(config: dict[str, Any], secret: str | None) -> dict[str, str]:
    """``storage_options`` for ``deltalake`` from the connection (kind-specific names)."""
    from pycaret_server.datasources.object_backends import (
        ambient_allowed,
        parse_azure_secret,
        parse_gcs_secret,
        parse_s3_secret,
        s3_endpoint,
    )

    kind = str(config.get("_kind") or "")
    opts: dict[str, str] = {}
    if kind == "s3":
        creds = parse_s3_secret(secret)
        endpoint, region, _style = s3_endpoint(config)
        opts["AWS_REGION"] = region
        if endpoint:
            opts["AWS_ENDPOINT_URL"] = endpoint
            if endpoint.startswith("http://"):
                opts["AWS_ALLOW_HTTP"] = "true"
        if creds:
            opts["AWS_ACCESS_KEY_ID"] = creds["access_key_id"]
            opts["AWS_SECRET_ACCESS_KEY"] = creds["secret_access_key"]
            if creds.get("session_token"):
                opts["AWS_SESSION_TOKEN"] = creds["session_token"]
        else:
            ambient_allowed(str(config.get("bucket")))
        if config.get("role_arn"):
            raise IntegrationError(
                ce.INVALID_CONFIG,
                "Delta tables cannot be read through an assumed role yet. Use access keys.",
                detail=True,
            )
    elif kind == "gcs":
        info = parse_gcs_secret(secret)
        if info:
            opts["GOOGLE_SERVICE_ACCOUNT_KEY"] = json.dumps(info)
        else:
            ambient_allowed(str(config.get("bucket")))
    elif kind in ("azure_blob", "adls_gen2"):
        creds_az = parse_azure_secret(secret)
        opts["AZURE_STORAGE_ACCOUNT_NAME"] = str(config.get("account") or "")
        if creds_az is None:
            ambient_allowed(str(config.get("account")))
        elif creds_az.get("account_key"):
            opts["AZURE_STORAGE_ACCOUNT_KEY"] = creds_az["account_key"]
        elif creds_az.get("sas_token"):
            opts["AZURE_STORAGE_SAS_TOKEN"] = creds_az["sas_token"]
        else:
            opts["AZURE_STORAGE_TENANT_ID"] = creds_az["tenant_id"]
            opts["AZURE_STORAGE_CLIENT_ID"] = creds_az["client_id"]
            opts["AZURE_STORAGE_CLIENT_SECRET"] = creds_az["client_secret"]
    return opts


def delta_uri(config: dict[str, Any], path: str) -> str:
    """The ``s3://`` / ``gs://`` / ``abfss://`` URI of a Delta table folder."""
    kind = str(config.get("_kind") or "")
    if kind == "s3":
        return f"s3://{config.get('bucket')}/{path}".rstrip("/")
    if kind == "gcs":
        return f"gs://{config.get('bucket')}/{path}".rstrip("/")
    container = config.get("container") or config.get("bucket")
    suffix = str(config.get("endpoint_suffix") or "core.windows.net")
    return f"abfss://{container}@{config.get('account')}.dfs.{suffix}/{path}".rstrip("/")


def _open_delta(config: dict[str, Any], target: Target) -> Any:
    try:
        from deltalake import DeltaTable
    except ImportError as exc:
        raise IntegrationError(ce.DRIVER_UNAVAILABLE) from exc
    kw: dict[str, Any] = {"storage_options": _delta_options(config, config.get("_secret_value"))}
    version = config.get("version")
    if version not in (None, ""):
        try:
            kw["version"] = int(version)
        except (TypeError, ValueError) as exc:
            raise IntegrationError(
                ce.INVALID_CONFIG, "The Delta version must be a whole number.", detail=True
            ) from exc
    return DeltaTable(delta_uri(config, target.path), **kw)


def _read_delta(config: dict[str, Any], target: Target, limit: int | None) -> Any:
    dt = _open_delta(config, target)
    row_cap = int(_settings().upload_max_rows)
    table = dt.to_pyarrow_dataset().head(row_cap + 1 if limit is None else limit)
    if limit is None and table.num_rows > row_cap:
        raise ObjectTooLargeError(
            f"The Delta table has more than {row_cap:,} rows (PYCARET_UPLOAD_MAX_ROWS)."
        )
    return table.to_pandas()


# ------------------------------------------------------------------- preview


def preview(
    backend: ObjectBackend, config: dict[str, Any], sample_rows: int, target: Target | None = None
) -> tuple[Any, int | None, int | None]:
    """``(sample frame, row count or None, total bytes or None)`` without reading everything."""
    import pandas as pd

    target = target or resolve_target(backend, config)
    if target.mode == "delta":
        dt = _open_delta(config, target)
        sample = dt.to_pyarrow_dataset().head(sample_rows).to_pandas()
        rows: int | None = None
        try:
            acts = dt.get_add_actions(flatten=True).to_pandas()
            if "num_records" in acts.columns:
                rows = int(acts["num_records"].sum())
        except Exception:  # noqa: BLE001 - statistics are optional
            rows = None
        return normalise_frame(sample), rows, None
    first = target.files[0]
    fmt, gz = detect_format(first.key) or (target.fmt, False)
    cap = int(_settings().object_max_preview_bytes)
    rows = None
    if fmt == "parquet" and first.size:
        import pyarrow.parquet as pq

        pf = pq.ParquetFile(RangeFile(backend, first.key, int(first.size)))
        batch = next(pf.iter_batches(batch_size=max(1, sample_rows)), None)
        sample_df = (
            batch.to_pandas() if batch is not None else pd.DataFrame(columns=pf.schema_arrow.names)
        )
        if len(target.files) <= 50:
            total = int(pf.metadata.num_rows)
            for other in target.files[1:]:
                total += int(
                    pq.ParquetFile(RangeFile(backend, other.key, int(other.size or 0))).metadata.num_rows
                )
            rows = total
    elif fmt in ("csv", "tsv") and (first.size or 0) > cap:
        raw = backend.read(first.key, 0, cap)
        if gz:
            raw = _partial_gunzip(raw, cap)
        cut = raw.rfind(b"\n")
        raw = raw[: cut + 1] if cut > 0 else raw
        sample_df = parse_bytes(raw, fmt, config=config, nrows=sample_rows)
    else:
        if (first.size or 0) > byte_cap(config):
            raise ObjectTooLargeError(
                "This file is too large to preview. Pick a smaller one or a Parquet / CSV file."
            )
        full = parse_bytes(backend.read(first.key), fmt, gz=gz, config=config)
        if len(target.files) == 1:
            rows = int(len(full))
        sample_df = full.head(sample_rows)
    if _partitioning(config) and target.mode == "folder":
        root = target.path + "/" if target.path else ""
        sample_df = _add_partitions(sample_df.copy(), _hive_columns(first.key, root))
    return normalise_frame(sample_df.head(sample_rows)), rows, target.total_bytes


# -------------------------------------------------------------------- errors


class WriteDisabledError(IntegrationError):
    """The connection is read-only (``allow_write`` is not set)."""

    def __init__(self) -> None:
        super().__init__(
            ce.INVALID_CONFIG,
            "This connection is read-only. Turn on writing in the connection to export files to it.",
            detail=True,
        )


class WritePathError(IntegrationError):
    """The key is outside the connection's ``write_prefix``."""

    def __init__(self, prefix: str) -> None:
        super().__init__(
            ce.INVALID_CONFIG, f"This connection only writes under {prefix}.", detail=True
        )
        self.prefix = prefix


# -------------------------------------------------------------------- driver


class ObjectStorageDriver(ProbedConnection, DatasourceDriver):
    kind = "s3"

    # -- helpers -------------------------------------------------------------
    def _config(self, config: dict[str, Any], secret: str | None = None) -> dict[str, Any]:
        out = dict(config)
        out["_kind"] = self.kind
        if secret is not None:
            out["_secret_value"] = secret
        return out

    def _backend(self, config: dict[str, Any], secret: str | None) -> ObjectBackend:
        return build_backend(self.kind, config, secret)

    # -- protocol ------------------------------------------------------------
    def check_connection(self, *, config: dict[str, Any], secret_value: str | None) -> None:
        backend = self._backend(config, secret_value)
        path = effective_path(config)
        backend.check(path)
        if path or str(config.get("format")) == "delta":
            resolve_target(backend, self._config(config, secret_value))

    def list_tables(self, *, config: dict[str, Any], secret_value: str | None) -> list[str]:
        """Readable files under the connection's prefix (at most one browse page)."""
        backend = self._backend(config, secret_value)
        root = effective_path(config)
        root = root.rstrip("/") + "/" if root else ""
        out: list[str] = []
        limit = int(_settings().object_browse_page_size)
        for obj in backend.walk(root, page_size=limit):
            if obj.size and detect_format(obj.key) and not _is_hidden(obj.key, root):
                out.append(obj.key)
                if len(out) >= limit:
                    break
        return out

    def introspect(
        self, *, config: dict[str, Any], secret_value: str | None, sample_rows: int = 20
    ) -> SchemaDescription:
        from pycaret_server.datasources._sql_common import (
            columns_from_dataframe,
            sample_rows_from_dataframe,
        )

        cfg = self._config(config, secret_value)
        backend = self._backend(config, secret_value)
        sample, rows, total = preview(backend, cfg, int(sample_rows))
        return SchemaDescription(
            columns=columns_from_dataframe(sample),
            row_count=rows,
            byte_count=total,
            sample_rows=sample_rows_from_dataframe(sample),
        )

    def read_full(self, *, config: dict[str, Any], secret_value: str | None) -> Any:
        cfg = self._config(config, secret_value)
        return read_frame(self._backend(config, secret_value), cfg)

    # -- browse / write ------------------------------------------------------
    def browse(
        self,
        *,
        config: dict[str, Any],
        secret_value: str | None,
        path: str = "",
        cursor: str | None = None,
        limit: int | None = None,
    ) -> dict[str, Any]:
        """One level of the bucket: sub-folders and objects, cursor-paged."""
        backend = self._backend(config, secret_value)
        bucket = _bucket_of(config)
        full = clean_path(path, bucket=bucket) or clean_path(config.get("prefix") or "", bucket=bucket)
        prefix = full.rstrip("/") + "/" if full else ""
        page_size = min(int(limit or _settings().object_browse_page_size), 1000)
        page = backend.list(prefix, cursor=cursor, limit=page_size, delimiter=True)
        prefixes = [
            {"name": p[len(prefix) :].rstrip("/"), "path": p} for p in page.prefixes if p != prefix
        ]
        objects = []
        for o in page.objects:
            if o.key == prefix:
                continue
            kind = detect_format(o.key)
            objects.append(
                {
                    "name": o.key[len(prefix) :],
                    "path": o.key,
                    "size": o.size,
                    "modified": o.modified,
                    "format": kind[0] if kind else None,
                }
            )
        parent = None
        if prefix:
            trimmed = prefix.rstrip("/")
            parent = trimmed.rsplit("/", 1)[0] + "/" if "/" in trimmed else ""
        return {
            "path": prefix,
            "parent": parent,
            "prefixes": prefixes,
            "objects": objects,
            "next_cursor": page.next_cursor,
            "delta": any(p["name"] == "_delta_log" for p in prefixes),
        }

    def write_object(
        self,
        *,
        config: dict[str, Any],
        secret_value: str | None,
        key: str,
        data: bytes,
        content_type: str | None = None,
    ) -> str:
        """Write ``data`` to ``key`` (bucket-relative) when the connection allows writes."""
        if config.get("allow_write") not in (True, "true", "1", 1):
            raise WriteDisabledError()
        key = clean_path(key, bucket=_bucket_of(config))
        if not key or key.endswith("/"):
            raise IntegrationError(ce.INVALID_CONFIG, "Give a file name to write to.", detail=True)
        wp = clean_path(config.get("write_prefix") or "").rstrip("/")
        if wp and not (key == wp or key.startswith(wp + "/")):
            raise WritePathError(wp)
        self._backend(config, secret_value).write(key, data, content_type)
        return key


class S3Driver(ObjectStorageDriver):
    kind = "s3"


class GcsDriver(ObjectStorageDriver):
    kind = "gcs"


class AzureBlobDriver(ObjectStorageDriver):
    kind = "azure_blob"
