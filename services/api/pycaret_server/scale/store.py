"""Partitioned Parquet datasets in the object store.

Layout: ``scale/<workspace>/<dataset>/part-00000.parquet`` ... plus
``_manifest.json``. Parts are written one at a time by
:class:`PartitionWriter` (never more than ``partition_rows`` buffered), and
read one at a time by :func:`iter_frames`. DuckDB needs files, so parts held
in S3 are copied into a bounded local disk cache (:func:`local_part_path`).
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import tempfile
import threading
import time
import uuid
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from pycaret_server.scale.errors import ScaleError

_log = logging.getLogger("pycaret.scale")

KEY_PREFIX = "scale"
_ID_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}")
_cache_lock = threading.Lock()


def _settings() -> Any:
    from pycaret_server.config import get_settings

    return get_settings()


def dataset_key(workspace_id: str, dataset_id: str, name: str) -> str:
    """Object-store key of one file of a dataset (ids are checked, never user text)."""
    if not _ID_RE.fullmatch(str(workspace_id)) or not _ID_RE.fullmatch(str(dataset_id)):
        raise ValueError("invalid workspace or dataset id for a scale key")
    if not re.fullmatch(r"(part-\d{5}\.parquet|_manifest\.json)", name):
        raise ValueError("invalid scale file name")
    return f"{KEY_PREFIX}/{workspace_id}/{dataset_id}/{name}"


def is_dataset_uri(uri: str | None, workspace_id: str, dataset_id: str) -> bool:
    """Does ``uri`` name a file of this workspace's dataset (as written by this module)?"""
    if not uri:
        return False
    tail = f"/{KEY_PREFIX}/{workspace_id}/{dataset_id}/"
    norm = uri.replace("\\", "/")
    if tail not in norm:
        return False
    name = norm.rsplit("/", 1)[-1]
    return bool(re.fullmatch(r"part-\d{5}\.parquet|_manifest\.json", name))


# ------------------------------------------------------------------ model


@dataclass
class Part:
    uri: str
    rows: int
    bytes: int

    def as_dict(self) -> dict[str, Any]:
        return {"uri": self.uri, "rows": self.rows, "bytes": self.bytes}


@dataclass
class PartitionedDataset:
    """What a reader needs: the parts, the unified schema and the size facts."""

    workspace_id: str
    dataset_id: str
    parts: list[Part] = field(default_factory=list)
    columns: list[dict[str, str]] = field(default_factory=list)
    row_bytes: float = 0.0
    truncated: bool = False

    @property
    def rows(self) -> int:
        return sum(p.rows for p in self.parts)

    @property
    def bytes(self) -> int:
        return sum(p.bytes for p in self.parts)

    @property
    def column_names(self) -> list[str]:
        return [c["name"] for c in self.columns]

    def manifest(self) -> dict[str, Any]:
        return {
            "version": 1,
            "dataset_id": self.dataset_id,
            "rows": self.rows,
            "bytes": self.bytes,
            "row_bytes": self.row_bytes,
            "truncated": self.truncated,
            "columns": self.columns,
            "parts": [p.as_dict() for p in self.parts],
        }

    @classmethod
    def from_row(cls, row: Any) -> PartitionedDataset:
        parts = [
            Part(str(p["uri"]), int(p.get("rows") or 0), int(p.get("bytes") or 0))
            for p in (row.partitions_json or [])
        ]
        for p in parts:  # a stored row is never followed anywhere else
            if not is_dataset_uri(p.uri, row.workspace_id, row.id):
                raise ScaleError(
                    "scale_dataset_unreadable",
                    "The stored data of this large dataset could not be read; prepare it again.",
                    status=409,
                )
        return cls(
            workspace_id=row.workspace_id,
            dataset_id=row.id,
            parts=parts,
            columns=list((row.schema_json or {}).get("columns") or []),
            row_bytes=float((row.schema_json or {}).get("row_bytes") or 0.0),
            truncated=bool(row.truncated),
        )


# ------------------------------------------------------------------ writer


def _widen(old: Any, new: Any) -> Any:
    """Type two parts can share: numeric -> double, null -> the other, else string."""
    import pyarrow as pa

    if pa.types.is_null(old):
        return new
    if pa.types.is_null(new) or old == new:
        return old
    if (pa.types.is_integer(old) or pa.types.is_floating(old)) and (
        pa.types.is_integer(new) or pa.types.is_floating(new)
    ):
        return pa.float64()
    if pa.types.is_timestamp(old) and pa.types.is_timestamp(new):
        return pa.timestamp("us")
    return pa.string()


class PartitionWriter:
    """Append Arrow tables or pandas frames; parts of ``partition_rows`` rows are flushed.

    ``max_rows`` is the safety cap: past it the writer raises
    ``scale_extract_cap_exceeded`` (``on_cap="fail"``) or stops accepting rows and
    marks the dataset truncated (``on_cap="truncate"``).
    """

    def __init__(
        self,
        workspace_id: str,
        dataset_id: str,
        *,
        partition_rows: int | None = None,
        max_rows: int | None = None,
        on_cap: str = "fail",
        store: Any = None,
    ) -> None:
        from pycaret_server.storage import get_object_store

        self.workspace_id = workspace_id
        self.dataset_id = dataset_id
        self.partition_rows = int(partition_rows or _settings().scale_partition_rows)
        self.max_rows = max_rows
        self.on_cap = on_cap
        self.store = store or get_object_store()
        self.parts: list[Part] = []
        self._buffer: list[Any] = []
        self._buffered = 0
        self._schema: Any = None
        self._written = 0
        self._widths: dict[str, list[float]] = {}
        self.truncated = False

    @property
    def rows_written(self) -> int:
        return self._written + self._buffered

    @property
    def full(self) -> bool:
        return self.truncated

    def write(self, data: Any) -> None:
        """Append a pandas DataFrame or a pyarrow Table / RecordBatch."""
        import pyarrow as pa

        if self.truncated:
            return
        table = _as_table(data)
        if table.num_rows == 0:
            if self._schema is None:
                self._schema = table.schema
            return
        if self.max_rows is not None and self.rows_written + table.num_rows > self.max_rows:
            room = self.max_rows - self.rows_written
            if self.on_cap != "truncate":
                raise ScaleError(
                    "scale_extract_cap_exceeded",
                    f"The data has more than {self.max_rows:,} rows, the most one large "
                    "dataset may hold here. Add a filter, or choose to keep the first rows.",
                    status=413,
                    max_rows=self.max_rows,
                )
            table = table.slice(0, max(0, room))
            self.truncated = True
        if self._schema is None:
            self._schema = table.schema
        else:
            fields = []
            for f in self._schema:
                if f.name in table.column_names:
                    fields.append(pa.field(f.name, _widen(f.type, table.schema.field(f.name).type)))
                else:
                    fields.append(f)
            for f in table.schema:
                if f.name not in self._schema.names:
                    fields.append(f)
            self._schema = pa.schema(fields)
        if table.num_rows:
            self._buffer.append(table)
            self._buffered += table.num_rows
        while self._buffered >= self.partition_rows:
            self._flush(self.partition_rows)

    def _flush(self, rows: int | None = None) -> None:
        import pyarrow as pa
        import pyarrow.parquet as pq

        if not self._buffer:
            return
        merged = pa.concat_tables([_conform(t, self._schema) for t in self._buffer])
        take = merged.num_rows if rows is None else min(rows, merged.num_rows)
        part, rest = merged.slice(0, take), merged.slice(take)
        self._buffer = [rest] if rest.num_rows else []
        self._buffered = rest.num_rows
        from pycaret_server.scale import memory

        for name, width in memory.text_widths(part.slice(0, min(part.num_rows, 5000))).items():
            self._widths.setdefault(name, []).append(width)
        name = f"part-{len(self.parts):05d}.parquet"
        fd, tmp = tempfile.mkstemp(suffix=".parquet", dir=_scratch_dir())
        os.close(fd)
        try:
            pq.write_table(part, tmp, compression="zstd")
            size = os.path.getsize(tmp)
            with open(tmp, "rb") as fh:
                uri = self.store.put_file(dataset_key(self.workspace_id, self.dataset_id, name), fh)
        finally:
            try:
                os.unlink(tmp)
            except OSError:
                pass
        self.parts.append(Part(uri, part.num_rows, size))
        self._written += part.num_rows

    def close(self) -> PartitionedDataset:
        """Flush the rest and write ``_manifest.json``; returns the dataset."""
        from pycaret_server.scale import memory

        self._flush()
        columns = [{"name": f.name, "type": str(f.type)} for f in (self._schema or [])]
        widths = {k: sum(v) / len(v) for k, v in self._widths.items() if v}
        row_bytes = memory.arrow_row_bytes(self._schema, widths) if self._schema else 0.0
        ds = PartitionedDataset(
            workspace_id=self.workspace_id,
            dataset_id=self.dataset_id,
            parts=list(self.parts),
            columns=columns,
            row_bytes=row_bytes,
            truncated=self.truncated,
        )
        self.store.put_bytes(
            dataset_key(self.workspace_id, self.dataset_id, "_manifest.json"),
            json.dumps(ds.manifest(), default=str).encode("utf-8"),
        )
        return ds

    def abort(self) -> None:
        """Delete what was written (a failed extraction leaves nothing behind)."""
        delete_parts(self.parts, store=self.store)
        self.parts = []
        self._buffer = []
        self._buffered = 0


def _as_table(data: Any) -> Any:
    import pyarrow as pa

    if isinstance(data, pa.Table):
        return data
    if isinstance(data, pa.RecordBatch):
        return pa.Table.from_batches([data])
    import pandas as pd

    if isinstance(data, pd.DataFrame):
        frame = data.copy()
        frame.columns = [str(c) for c in frame.columns]
        try:
            return pa.Table.from_pandas(frame, preserve_index=False)
        except (pa.ArrowInvalid, pa.ArrowTypeError, TypeError, ValueError):
            pass
        for c in frame.columns:  # mixed Python objects -> text, as the CSV path would
            if frame[c].dtype == object:
                frame[c] = frame[c].map(
                    lambda v: None if v is None or v != v else v if isinstance(v, str) else str(v)
                )
        return pa.Table.from_pandas(frame, preserve_index=False)
    raise TypeError(f"cannot write {type(data).__name__} to a partitioned dataset")


def table_from_rows(columns: list[str], rows: list[tuple]) -> Any:
    """Arrow table from DBAPI rows, built column-wise (no pandas type guessing)."""
    import decimal

    import pyarrow as pa

    arrays = []
    for j, _name in enumerate(columns):
        values = [r[j] for r in rows]
        try:
            if any(isinstance(v, decimal.Decimal) for v in values[:1000]):
                values = [float(v) if isinstance(v, decimal.Decimal) else v for v in values]
            arrays.append(pa.array(values))
        except (pa.ArrowInvalid, pa.ArrowTypeError, TypeError, ValueError):
            arrays.append(pa.array([None if v is None else str(v) for v in values], pa.string()))
    return pa.table(arrays, names=[str(c) for c in columns])


def _conform(table: Any, schema: Any) -> Any:
    """``table`` with ``schema``'s columns (missing ones null) cast to its types."""
    import pyarrow as pa

    cols = []
    for f in schema:
        if f.name in table.column_names:
            col = table.column(f.name)
            if col.type != f.type:
                try:
                    col = col.cast(f.type)
                except (pa.ArrowInvalid, pa.ArrowNotImplementedError):
                    col = col.cast(pa.string()) if f.type == pa.string() else col
            cols.append(col)
        else:
            cols.append(pa.nulls(table.num_rows, f.type))
    return pa.table(cols, names=schema.names)


# ------------------------------------------------------------------ reader


def _scratch_dir() -> str:
    root = _settings().scale_local_cache_dir
    path = Path(root) if root else Path(tempfile.gettempdir()) / "pycaret-scale"
    path.mkdir(parents=True, exist_ok=True)
    return str(path)


def local_part_path(uri: str, store: Any = None) -> Path:
    """A local file for ``uri``: the file itself on a local store, else a cached copy."""
    from pycaret_server.datasources.uploads import local_file

    p = local_file(uri)
    if p is not None:
        return p
    from pycaret_server.storage import get_object_store

    store = store or get_object_store()
    cache = Path(_scratch_dir()) / "parts"
    cache.mkdir(parents=True, exist_ok=True)
    target = cache / (hashlib.sha256(uri.encode("utf-8")).hexdigest()[:40] + ".parquet")
    if target.is_file():
        os.utime(target)
        return target
    tmp = cache / f".{uuid.uuid4().hex}.part"
    try:
        with store.open(uri) as src, tmp.open("wb") as out:
            while chunk := src.read(1024 * 1024):
                out.write(chunk)
        tmp.replace(target)
    except Exception as exc:  # noqa: BLE001
        tmp.unlink(missing_ok=True)
        raise ScaleError(
            "scale_dataset_unreadable",
            "The stored data of this large dataset could not be read; prepare it again.",
            status=409,
        ) from exc
    _evict_cache(cache, keep=target)
    return target


def _evict_cache(cache: Path, keep: Path) -> None:
    """Drop the least recently used cached parts beyond ``scale_local_cache_max_bytes``."""
    cap = int(_settings().scale_local_cache_max_bytes)
    with _cache_lock:
        files = [(p.stat().st_mtime, p.stat().st_size, p) for p in cache.glob("*.parquet")]
        total = sum(s for _, s, _ in files)
        for _, size, p in sorted(files):
            if total <= cap:
                break
            if p == keep:
                continue
            try:
                p.unlink()
                total -= size
            except OSError:
                pass


def local_paths(ds: PartitionedDataset) -> list[Path]:
    """Every part as a local file (DuckDB); refuses when the cache cannot hold them."""
    remote = sum(p.bytes for p in ds.parts if not str(p.uri).startswith("file://"))
    if remote > int(_settings().scale_local_cache_max_bytes):
        raise ScaleError(
            "scale_cache_too_small",
            "This dataset is larger than the local disk cache for large data; ask an "
            "administrator to raise it, or work on a filtered copy.",
            status=413,
        )
    return [local_part_path(p.uri) for p in ds.parts]


def iter_tables(
    ds: PartitionedDataset, columns: list[str] | None = None, batch_rows: int | None = None
) -> Iterator[Any]:
    """Arrow tables part by part (or ``batch_rows`` at a time), cast to the dataset schema."""
    import pyarrow as pa
    import pyarrow.parquet as pq

    want = columns or ds.column_names
    schema = pa.schema(
        [(c["name"], _type_from_text(c["type"])) for c in ds.columns if c["name"] in want]
    )
    for part in ds.parts:
        path = local_part_path(part.uri)
        pf = pq.ParquetFile(str(path))
        present = [c for c in want if c in pf.schema_arrow.names]
        if batch_rows:
            for batch in pf.iter_batches(batch_size=int(batch_rows), columns=present):
                yield _conform(pa.Table.from_batches([batch]), schema)
        else:
            yield _conform(pf.read(columns=present), schema)


def iter_frames(
    ds: PartitionedDataset, columns: list[str] | None = None, batch_rows: int | None = None
) -> Iterator[Any]:
    """pandas frames part by part: the only way the scale layer touches pandas."""
    for t in iter_tables(ds, columns, batch_rows):
        yield t.to_pandas()


def read_frame(ds: PartitionedDataset, columns: list[str] | None = None, *, what: str) -> Any:
    """The whole dataset as one frame, after the memory guardrail."""
    import pandas as pd

    from pycaret_server.scale import memory

    memory.admit(ds.rows, _row_bytes_for(ds, columns), what=what)
    frames = list(iter_frames(ds, columns))
    if not frames:
        return pd.DataFrame(columns=columns or ds.column_names)
    return pd.concat(frames, ignore_index=True)


def _row_bytes_for(ds: PartitionedDataset, columns: list[str] | None) -> float:
    if not columns or not ds.columns:
        return ds.row_bytes or 64.0
    share = len([c for c in ds.columns if c["name"] in columns]) / max(1, len(ds.columns))
    return max(8.0, (ds.row_bytes or 64.0) * share)


def _type_from_text(text: str) -> Any:
    import pyarrow as pa

    simple = {
        "bool": pa.bool_(),
        "int8": pa.int8(),
        "int16": pa.int16(),
        "int32": pa.int32(),
        "int64": pa.int64(),
        "uint8": pa.uint8(),
        "uint16": pa.uint16(),
        "uint32": pa.uint32(),
        "uint64": pa.uint64(),
        "float": pa.float32(),
        "double": pa.float64(),
        "string": pa.string(),
        "large_string": pa.large_string(),
        "date32[day]": pa.date32(),
        "null": pa.null(),
    }
    if text in simple:
        return simple[text]
    m = re.fullmatch(r"timestamp\[(s|ms|us|ns)(?:, tz=(.+))?\]", text)
    if m:
        return pa.timestamp(m.group(1), tz=m.group(2))
    return pa.string()


def delete_parts(parts: Iterable[Part], store: Any = None) -> int:
    from pycaret_server.storage import get_object_store

    store = store or get_object_store()
    n = 0
    for p in parts:
        try:
            store.delete(p.uri)
            n += 1
        except Exception:  # noqa: BLE001
            _log.warning("could not delete a scale part", exc_info=True)
    return n


def delete_dataset_files(workspace_id: str, dataset_id: str, parts: Iterable[Part]) -> int:
    from pycaret_server.storage import get_object_store

    store = get_object_store()
    n = delete_parts(parts, store=store)
    try:
        store.delete(_manifest_uri(store, workspace_id, dataset_id))
    except Exception:  # noqa: BLE001
        pass
    return n


def _manifest_uri(store: Any, workspace_id: str, dataset_id: str) -> str:
    key = dataset_key(workspace_id, dataset_id, "_manifest.json")
    uri_for = getattr(store, "_uri_for", None)
    if uri_for is None:
        return key
    try:
        return uri_for(key)  # s3: from the key
    except TypeError:
        return key
    except Exception:  # noqa: BLE001 - local store expects a Path
        return key


def now_ms() -> int:
    return int(time.time() * 1000)
