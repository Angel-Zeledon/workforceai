"""Object-store resolution for uploaded-file DataSources.

An uploaded CSV / Excel / Parquet file is *written* in exactly one place
(``api/data_sources.py``) but *read* from six: the three upload drivers,
the EDA profile endpoint, the two LLM advisories, the plot re-loader and
the run orchestrator. Before this module each reader re-derived its own
answer to "where do the bytes live", and half of them assumed a local
filesystem path. That assumption held only because uploads recorded a
bare absolute path — which ``S3ObjectStore`` rejects outright, so under
``PYCARET_STORAGE_BACKEND=minio`` every read of an uploaded file failed.

Everything therefore funnels through :func:`read_upload_bytes` here, and
the resolution order is deliberately *local file first, object store
second*:

- ``s3://bucket/key`` — a MinIO/S3 upload. Only the object store can
  serve it.
- ``file:///abs/path`` — what ``LocalFsObjectStore.put_file`` returns.
- a bare absolute path — what uploads recorded before this module
  existed, and what ``api/sample_data.py`` still records for the
  read-only sample CSVs baked into the image. Those samples are NOT in
  the bucket, so a MinIO deploy must keep reading them off the local
  disk; going to the object store first would break the one upload-kind
  path that currently works there.

Only server-issued locations are honoured (security audit DC-1). A
DataSource ``config`` is JSON that older routes stored exactly as the
caller sent it, so a location in it is never trusted on its own:
:func:`check_upload_location` accepts an upload key under
``artifact_dir/data-sources/`` (bare path or ``file://`` URI), an
``s3://<bucket>/data-sources/...`` key, or a CSV in the bundled samples
directory, and nothing else. ``/etc/passwd``, a run's ``pipeline.pkl`` or
another bucket prefix are refused before any byte is read, and the error
never names the location (DC-7).

Every location is also bound to a workspace (follow-up sdc2). New uploads
are keyed ``data-sources/<workspace_id>/<uuid>.<ext>`` and every read,
delete and purge passes the requesting row's workspace, so a row naming
another workspace's upload is refused (:func:`authorize_upload`). Keys
from before the prefix (``data-sources/<uuid>.<ext>``) stay readable by
the workspace whose upload row created the object: the earliest upload
row naming it. A row forged before the location checks could only name
an object that already existed, so the forgery is always the later row.
The bundled samples are shared by design and readable from any workspace.

Deletion is narrower still (DC-5): :func:`delete_upload` only removes
``data-sources/[<workspace_id>/]<uuid>.<ext>`` objects of the deleting
row's own workspace and never a sample, and the routes also keep an object
another row of the same workspace still names (:func:`upload_is_shared`).
"""

from __future__ import annotations

import logging
import re
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any, BinaryIO, NamedTuple
from urllib.parse import unquote, urlparse

_log = logging.getLogger(__name__)

# Key namespace for uploaded files, mirroring ``runs/<id>/pipeline.pkl``
# and ``notebooks/<id>.ipynb`` — one prefix per artifact family, so a
# bucket listing stays readable and a lifecycle rule can target uploads
# without touching run output. Since sdc2 every upload sits one level
# further down, under its workspace id.
UPLOAD_KEY_PREFIX = "data-sources"

# DataSource kinds whose ``config`` names a stored file. Only these are ever
# read or deleted through this module.
UPLOAD_KINDS = frozenset({"csv_upload", "excel_upload", "parquet_upload", "derived"})

# Kinds whose stored file is a CSV every reader (runs, profile, notebooks, LLM
# advice) can open: an uploaded CSV, and a dataset built by a "Prepare data" recipe.
CSV_KINDS = frozenset({"csv_upload", "derived"})

# Stamped by ``resolve_datasource_read`` from the row's ``workspace_id`` so the
# upload drivers know whose read this is. A stored value is never trusted.
UPLOAD_WORKSPACE_KEY = "_upload_workspace_id"

# Config keys only the server may write. A caller-supplied config (connector
# registration, connections) has them stripped: the location keys are what
# the upload readers follow, ``connection_id`` decides which secret a source
# receives, ``source`` marks bundled samples, and the workspace stamp says
# whose upload a driver may read.
SERVER_ONLY_CONFIG_KEYS = frozenset(
    {
        "path",
        "stored_path",
        "uri",
        "connection_id",
        "source",
        "manifest_uri",
        "image_features",
        "text_prep",
        "text_features",
        "_image_source_id",
        "refresh_url_secret",
        # The partitioned (out-of-core) copy of a source, written by ``scale/``.
        "scale_dataset_id",
        "_byte_cap",
        # w1-connectors: the plan's row cap and the incremental watermark are server-computed.
        "_row_cap",
        "_increment",
        UPLOAD_WORKSPACE_KEY,
    }
)

# An upload's object name: ``<uuid4>.<ext>`` (the upload routes mint both).
_UPLOAD_NAME = re.compile(
    r"[0-9a-fA-F]{8}-(?:[0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12}\.[A-Za-z0-9]{1,16}"
)
# A workspace segment: a ``Workspace.id`` (UUID), loose enough for test ids
# but never ``.``, ``..`` or a separator.
_WORKSPACE_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}")
# An object name under the prefix (or a workspace directory): no separator.
_KEY_PART = re.compile(r"[^/\\]+")

_GENERIC_READ_ERROR = "could not read the uploaded file; upload it again"


class UploadLocation(NamedTuple):
    """Where an upload lives, as far as ownership is concerned.

    ``kind`` is ``"local"``, ``"store"`` or ``"sample"``. ``workspace_id`` is
    the key's workspace segment, ``None`` for a legacy flat key or a sample.
    ``name`` is the object's file name.
    """

    kind: str
    workspace_id: str | None
    name: str

    @property
    def identity(self) -> tuple[str | None, str]:
        """Same object whatever the spelling (bare path, ``file://``, ``s3://``)."""
        return (self.workspace_id, self.name)


def strip_server_only_keys(config: Mapping[str, Any] | None) -> dict[str, Any]:
    """Copy of a caller-supplied ``config`` without the server-only keys."""
    return {k: v for k, v in dict(config or {}).items() if k not in SERVER_ONLY_CONFIG_KEYS}


def upload_key(workspace_id: str, file_id: str, suffix: str) -> str:
    """Return the object-store key for one uploaded file.

    Parameters
    ----------
    workspace_id
        The uploading workspace. It becomes the key's first segment, which
        every reader compares with the requesting row's workspace.
    file_id
        Opaque per-upload UUID. Never the user-supplied filename — that
        would let a caller choose keys in the bucket.
    suffix
        Extension including the dot (``".csv"``). Kept because several
        readers sniff the format from the URI rather than the DB ``kind``.
    """
    if not _WORKSPACE_RE.fullmatch(str(workspace_id)):
        raise ValueError("invalid workspace id for an upload key")
    return f"{UPLOAD_KEY_PREFIX}/{workspace_id}/{file_id}{suffix}"


def upload_uri(config: Mapping[str, Any] | None) -> str | None:
    """Pull the stored location out of a DataSource ``config``.

    Three spellings exist in the wild (``path`` from the upload routes,
    ``stored_path`` from Phase-2 rows, ``uri`` from hand-written configs);
    the drivers already accepted all three, so this keeps doing that
    rather than migrating rows. The value is *not* validated here — see
    :func:`check_upload_location` and :func:`authorize_upload`.
    """
    if not config:
        return None
    value = config.get("path") or config.get("stored_path") or config.get("uri")
    return str(value) if value else None


def local_file(uri: str | None) -> Path | None:
    """Return a readable local :class:`Path` for ``uri``, else ``None``.

    ``None`` means "not on this filesystem", which is the signal every
    caller uses to fall through to the object store. Returning ``None``
    for a *missing* local file matters as much as for an ``s3://`` URI:
    a stale bare path from an old DB row should be retried against the
    bucket rather than reported as gone.

    This only translates a URI into a path; whether the path may be read
    as an upload is :func:`check_upload_location`'s decision.
    """
    if not uri or uri.startswith("s3://"):
        return None
    if uri.startswith("file://"):
        # ``Path.as_uri()`` percent-encodes, and urlparse keeps the drive
        # colon on Windows' ``file:///C:/...`` — undo both.
        raw = unquote(urlparse(uri).path)
        if raw.startswith("/") and len(raw) > 3 and raw[2] == ":":
            raw = raw[1:]
        candidate = Path(raw)
    else:
        candidate = Path(uri)
    try:
        return candidate if candidate.is_file() else None
    except OSError:
        # A URI-shaped string can be an illegal path on Windows.
        return None


def _samples_root() -> Path | None:
    """Resolved bundled-samples directory, or ``None`` when there is none."""
    try:
        from pycaret_server.api.sample_data import _datasets_dir

        return _datasets_dir().resolve()
    except Exception:  # noqa: BLE001 — no samples shipped / env misconfigured
        return None


def _is_within(p: Path, root: Path | None) -> bool:
    if root is None:
        return False
    try:
        p.relative_to(root)
    except ValueError:
        return False
    return True


def _as_path(uri: str) -> Path | None:
    """The resolved filesystem path a ``file://`` URI or absolute path names."""
    if uri.startswith("file://"):
        raw = unquote(urlparse(uri).path)
        if raw.startswith("/") and len(raw) > 3 and raw[2] == ":":
            raw = raw[1:]
    else:
        raw = uri
    candidate = Path(raw)
    if not candidate.is_absolute():
        return None
    try:
        return candidate.resolve()
    except (OSError, RuntimeError):
        return None


def _key_location(kind: str, parts: list[str]) -> UploadLocation | None:
    """Classify the parts of a key below ``data-sources/``."""
    if any(p in ("", ".", "..") or not _KEY_PART.fullmatch(p) for p in parts):
        return None
    if len(parts) == 1:
        return UploadLocation(kind, None, parts[0])
    if len(parts) == 2 and _WORKSPACE_RE.fullmatch(parts[0]):
        return UploadLocation(kind, parts[0], parts[1])
    return None


def locate_upload(uri: str | None) -> UploadLocation | None:
    """Classify ``uri`` as a server-issued upload location, else ``None``.

    ``"local"`` is ``artifact_dir/data-sources/[<ws>/]<name>`` (after
    resolving ``..`` and symlinks), ``"store"`` an ``s3://`` key of the
    same shape (the store itself refuses a foreign bucket), ``"sample"`` a
    CSV inside the bundled samples tree.
    """
    if not uri:
        return None
    if uri.startswith("s3://"):
        key = urlparse(uri).path.lstrip("/")
        head, _, rest = key.partition("/")
        if head != UPLOAD_KEY_PREFIX or not rest:
            return None
        return _key_location("store", rest.split("/"))
    if "://" in uri and not uri.startswith("file://"):
        return None
    p = _as_path(uri)
    if p is None:
        return None
    root = _artifact_root()
    if root is not None:
        base = root / UPLOAD_KEY_PREFIX
        if _is_within(p, base) and p != base:
            return _key_location("local", list(p.relative_to(base).parts))
    if p.suffix.lower() == ".csv" and _is_within(p, _samples_root()):
        return UploadLocation("sample", None, p.name)
    return None


def check_upload_location(uri: str | None) -> str | None:
    """``"local"``, ``"sample"`` or ``"store"`` for a server-issued location, else ``None``.

    Location only: whose upload it is, is :func:`authorize_upload`'s call.
    """
    loc = locate_upload(uri)
    return loc.kind if loc is not None else None


def upload_object_name(uri: str | None) -> str | None:
    """``<uuid>.<ext>`` when ``uri`` names a deletable upload, else ``None``.

    Samples and anything whose name was not minted by the upload routes are
    never deletable, whatever row points at them.
    """
    loc = locate_upload(uri)
    if loc is None or loc.kind not in ("local", "store"):
        return None
    return loc.name if _UPLOAD_NAME.fullmatch(loc.name) else None


def _upload_rows(db: Any) -> list[tuple[str, str, Any, Any]]:
    """``(id, workspace_id, created_at, config)`` of every upload-kind row."""
    from sqlalchemy import select

    from pycaret_server.db import DataSource

    return [
        tuple(r)
        for r in db.execute(
            select(
                DataSource.id, DataSource.workspace_id, DataSource.created_at, DataSource.config
            ).where(DataSource.kind.in_(UPLOAD_KINDS))
        )
    ]


def _with_session(db: Any, fn):  # noqa: ANN001, ANN202 — tiny internal helper
    if db is not None:
        return fn(db)
    from pycaret_server.db import session as sess_mod

    with sess_mod.session_factory() as own:
        return fn(own)


def legacy_upload_owner(db: Any, name: str) -> str | None:
    """Workspace owning the legacy flat object ``data-sources/<name>``, else ``None``.

    The owner is the workspace of the earliest upload-kind row naming the
    object: the row its upload route created. ``None`` when no row names it
    or when rows of two workspaces share the earliest timestamp.
    """

    def _owner(session: Any) -> str | None:
        firsts: list[tuple[Any, str]] = []
        for _id, ws_id, created_at, cfg in _upload_rows(session):
            loc = locate_upload(upload_uri(cfg))
            if loc is not None and loc.kind != "sample" and loc.identity == (None, name):
                firsts.append((created_at, ws_id))
        if not firsts:
            return None
        firsts.sort(key=lambda t: (t[0] is None, t[0]))
        earliest = firsts[0][0]
        owners = {ws for ts, ws in firsts if ts == earliest}
        return owners.pop() if len(owners) == 1 else None

    return _with_session(db, _owner)


def authorize_upload(uri: str | None, workspace_id: str | None, *, db: Any = None) -> bool:
    """May a row of ``workspace_id`` read (or delete) the upload at ``uri``?

    - a sample: yes, samples are shared and read-only;
    - ``data-sources/<ws>/<name>``: only when ``<ws>`` is ``workspace_id``;
    - legacy ``data-sources/<name>``: only for its owner
      (:func:`legacy_upload_owner`); needs the DB, opened here if ``db`` is
      ``None``.

    Every caller passes the workspace of the row that owns the work (the
    DataSource, Run, Deployment or batch). ``workspace_id=None`` reads
    nothing but the samples: the orchestrator and workers resolve the Run's
    workspace before loading (follow-up ORCHWS), so there is no "any owner"
    mode left for a stored payload to fall into.
    """
    loc = locate_upload(uri)
    if loc is None:
        return False
    if loc.kind == "sample":
        return True
    if not workspace_id:
        return False
    if loc.workspace_id is not None:
        return loc.workspace_id == workspace_id
    try:
        owner = legacy_upload_owner(db, loc.name)
    except Exception as exc:  # noqa: BLE001 — no DB, no legacy read
        _log.warning("could not resolve the owner of a legacy upload: %s", exc)
        return False
    return owner is not None and owner == workspace_id


def driver_workspace(config: Mapping[str, Any] | None) -> str:
    """The workspace an upload driver reads for, from ``resolve_datasource_read``.

    Raises
    ------
    DatasourceDriverError
        When the config carries no stamp: drivers read uploads only for a
        DataSource row, never for a bare config.
    """
    from pycaret_server.datasources.base import DatasourceDriverError

    ws = (config or {}).get(UPLOAD_WORKSPACE_KEY)
    if not isinstance(ws, str) or not ws:
        _log.warning("refused an upload read without a workspace")
        raise DatasourceDriverError(_GENERIC_READ_ERROR)
    return ws


def _checked_uri(config: Mapping[str, Any] | None, workspace_id: str | None, db: Any) -> str:
    from pycaret_server.datasources.base import DatasourceDriverError

    uri = upload_uri(config)
    if not uri:
        raise DatasourceDriverError("upload config missing 'path' / 'stored_path' / 'uri'")
    if check_upload_location(uri) is None:
        _log.warning("refused to read an upload outside the upload locations: %r", uri)
        raise DatasourceDriverError(_GENERIC_READ_ERROR)
    if not authorize_upload(uri, workspace_id, db=db):
        _log.warning("refused to read an upload of another workspace for %s: %r", workspace_id, uri)
        raise DatasourceDriverError(_GENERIC_READ_ERROR)
    return uri


def read_upload_bytes(
    config: Mapping[str, Any] | None, *, workspace_id: str | None, db: Any = None
) -> bytes:
    """Return the full bytes of an uploaded file for a row of ``workspace_id``.

    Raises
    ------
    DatasourceDriverError
        If the config carries no location, the location is not a
        server-issued one or belongs to another workspace, or neither the
        local filesystem nor the object store can produce the bytes. The
        message never names the location.
    """
    from pycaret_server.datasources.base import DatasourceDriverError

    uri = _checked_uri(config, workspace_id, db)
    p = local_file(uri)
    if p is not None:
        return p.read_bytes()

    from pycaret_server.storage import get_object_store

    try:
        return get_object_store().get_bytes(uri)
    except Exception as exc:  # noqa: BLE001 — ObjectStoreError + driver-specific errors
        _log.warning("could not read upload at %r: %s", uri, exc)
        raise DatasourceDriverError(_GENERIC_READ_ERROR) from exc


def open_upload(
    config: Mapping[str, Any] | None, *, workspace_id: str | None, db: Any = None
) -> BinaryIO:
    """Open an uploaded file for streaming reads.

    Same resolution and checks as :func:`read_upload_bytes`; used where a
    reader can consume a file object instead of materialising the blob.
    """
    from pycaret_server.datasources.base import DatasourceDriverError

    uri = _checked_uri(config, workspace_id, db)
    p = local_file(uri)
    if p is not None:
        return p.open("rb")

    from pycaret_server.storage import get_object_store

    try:
        return get_object_store().open(uri)
    except Exception as exc:  # noqa: BLE001
        _log.warning("could not open upload at %r: %s", uri, exc)
        raise DatasourceDriverError(_GENERIC_READ_ERROR) from exc


def upload_stamp(
    config: Mapping[str, Any] | None, *, workspace_id: str | None, db: Any = None
) -> tuple[int, int] | None:
    """Return a cheap ``(mtime_ns, size)`` change-detector, or ``None`` if gone.

    Feeds the profile cache. Object stores have no cheap mtime, so remote
    objects report ``mtime_ns=0`` and rely on size alone — a weaker
    invalidation, but uploaded files are immutable once written and the
    ``/refresh`` endpoint clears the entry explicitly. A location the
    server did not issue, or another workspace's, reports ``None`` ("gone").
    """
    uri = upload_uri(config)
    if not uri or not authorize_upload(uri, workspace_id, db=db):
        return None
    p = local_file(uri)
    if p is not None:
        try:
            st = p.stat()
            return int(st.st_mtime_ns), int(st.st_size)
        except OSError:
            return None

    from pycaret_server.storage import get_object_store

    try:
        size = get_object_store().size(uri)
    except Exception:  # noqa: BLE001
        return None
    return None if size is None else (0, int(size))


def _artifact_root() -> Path | None:
    """Resolved ``settings.artifact_dir``, or ``None`` if it can't be read.

    ``None`` makes :func:`owned_by_this_deployment` answer "no", so a
    config-resolution failure suppresses a delete rather than widening one.
    """
    try:
        from pycaret_server.config import get_settings

        return Path(get_settings().artifact_dir).resolve()
    except Exception:  # noqa: BLE001 — settings can raise on a broken env
        return None


def owned_by_this_deployment(p: Path) -> bool:
    """Is ``p`` a file this deployment created and may therefore destroy?

    Ownership is decided by *location*, not by the shape of the URI. The
    alternative — "a bare path is not ours, a ``file://``/``s3://`` URI
    is" — reads the wrong signal: bundled samples and pre-Phase-2 uploads
    are spelled identically, so it would either orphan every legacy upload
    or keep deleting the shipped datasets. Everything this deployment
    writes goes through ``LocalFsObjectStore``, which is rooted at
    ``artifact_dir``, and legacy uploads landed under
    ``artifact_dir/data-sources/`` too — so containment separates the two
    populations exactly, and keeps separating them for any future file
    that arrives by a route nobody has thought of yet.
    """
    root = _artifact_root()
    if root is None:
        return False
    try:
        p.resolve().relative_to(root)
    except (OSError, ValueError):
        # ValueError = not under root (or a different Windows drive).
        return False
    return True


def delete_upload(config: Mapping[str, Any] | None, *, workspace_id: str, db: Any = None) -> None:
    """Best-effort removal of an uploaded file of ``workspace_id``. Idempotent.

    Deleting a DataSource row must not 500 because the bucket is briefly
    unreachable — the row is the source of truth and an orphaned object
    is recoverable, an undeletable DataSource is not.

    Only ``data-sources/[<ws>/]<uuid>.<ext>`` objects that
    :func:`authorize_upload` grants to ``workspace_id`` are removed. The
    bundled sample CSVs are registered as DataSource rows pointing at
    read-only, shared-by-every-user files, and a forged row could name a
    run's pickle or another workspace's upload: none of these is ever
    touched. The caller still deletes the row — only the file survives.
    Callers that can see the DB also check :func:`upload_is_shared` first.
    """
    uri = upload_uri(config)
    if uri is None or upload_object_name(uri) is None:
        return
    if not authorize_upload(uri, workspace_id, db=db):
        return
    p = local_file(uri)
    if p is not None:
        if owned_by_this_deployment(p):
            p.unlink(missing_ok=True)
        return
    if not uri.startswith("s3://"):
        return

    from pycaret_server.storage import get_object_store

    try:
        get_object_store().delete(uri)
    except Exception:  # noqa: BLE001
        pass


def upload_is_shared(
    db: Any,
    uri: str | None,
    *,
    workspace_id: str,
    exclude_data_source_ids: Iterable[str] = (),
) -> bool:
    """Does another upload row of ``workspace_id`` name the same object?

    An upload belongs to its workspace (:func:`authorize_upload`). A row of
    another workspace naming it can only be a forgery from before the
    location checks (DC-5): it neither keeps the object alive nor can delete
    it. Only a second row of the same workspace keeps it.
    """
    loc = locate_upload(uri)
    if loc is None or upload_object_name(uri) is None:
        return False
    skip_ids = set(exclude_data_source_ids)
    for ds_id, ws_id, _created, cfg in _upload_rows(db):
        if ds_id in skip_ids or ws_id != workspace_id:
            continue
        other = locate_upload(upload_uri(cfg))
        if other is not None and other.kind != "sample" and other.identity == loc.identity:
            return True
    return False
