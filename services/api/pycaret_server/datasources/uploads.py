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

Deletion is asymmetric to reading, and deliberately so: this module will
read a file from anywhere it can find one, but :func:`delete_upload` only
unlinks files under the artifact root. See
:func:`owned_by_this_deployment`.
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any, BinaryIO
from urllib.parse import unquote, urlparse

# Key namespace for uploaded files, mirroring ``runs/<id>/pipeline.pkl``
# and ``notebooks/<id>.ipynb`` — one flat prefix per artifact family, so
# a bucket listing stays readable and a lifecycle rule can target uploads
# without touching run output.
UPLOAD_KEY_PREFIX = "data-sources"


def upload_key(file_id: str, suffix: str) -> str:
    """Return the object-store key for one uploaded file.

    Parameters
    ----------
    file_id
        Opaque per-upload UUID. Never the user-supplied filename — that
        would let a caller choose keys in the bucket.
    suffix
        Extension including the dot (``".csv"``). Kept because several
        readers sniff the format from the URI rather than the DB ``kind``.
    """
    return f"{UPLOAD_KEY_PREFIX}/{file_id}{suffix}"


def upload_uri(config: Mapping[str, Any] | None) -> str | None:
    """Pull the stored location out of a DataSource ``config``.

    Three spellings exist in the wild (``path`` from the upload routes,
    ``stored_path`` from Phase-2 rows, ``uri`` from hand-written configs);
    the drivers already accepted all three, so this keeps doing that
    rather than migrating rows.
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


def read_upload_bytes(config: Mapping[str, Any] | None) -> bytes:
    """Return the full bytes of an uploaded file.

    Raises
    ------
    DatasourceDriverError
        If the config carries no location, or neither the local
        filesystem nor the object store can produce the bytes.
    """
    from pycaret_server.datasources.base import DatasourceDriverError

    uri = upload_uri(config)
    if not uri:
        raise DatasourceDriverError("upload config missing 'path' / 'stored_path' / 'uri'")
    p = local_file(uri)
    if p is not None:
        return p.read_bytes()

    from pycaret_server.storage import get_object_store

    try:
        return get_object_store().get_bytes(uri)
    except Exception as exc:  # noqa: BLE001 — ObjectStoreError + driver-specific errors
        raise DatasourceDriverError(f"could not read upload at {uri!r}: {exc}") from exc


def open_upload(config: Mapping[str, Any] | None) -> BinaryIO:
    """Open an uploaded file for streaming reads.

    Same resolution as :func:`read_upload_bytes`; used where a reader can
    consume a file object instead of materialising the whole blob.
    """
    from pycaret_server.datasources.base import DatasourceDriverError

    uri = upload_uri(config)
    if not uri:
        raise DatasourceDriverError("upload config missing 'path' / 'stored_path' / 'uri'")
    p = local_file(uri)
    if p is not None:
        return p.open("rb")

    from pycaret_server.storage import get_object_store

    try:
        return get_object_store().open(uri)
    except Exception as exc:  # noqa: BLE001
        raise DatasourceDriverError(f"could not read upload at {uri!r}: {exc}") from exc


def upload_stamp(config: Mapping[str, Any] | None) -> tuple[int, int] | None:
    """Return a cheap ``(mtime_ns, size)`` change-detector, or ``None`` if gone.

    Feeds the profile cache. Object stores have no cheap mtime, so remote
    objects report ``mtime_ns=0`` and rely on size alone — a weaker
    invalidation, but uploaded files are immutable once written and the
    ``/refresh`` endpoint clears the entry explicitly.
    """
    uri = upload_uri(config)
    if not uri:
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


def delete_upload(config: Mapping[str, Any] | None) -> None:
    """Best-effort removal of an uploaded file. Idempotent.

    Deleting a DataSource row must not 500 because the bucket is briefly
    unreachable — the row is the source of truth and an orphaned object
    is recoverable, an undeletable DataSource is not.

    Files outside the artifact root are left alone entirely. The bundled
    sample CSVs under ``<image>/datasets`` are registered as DataSource
    rows pointing at read-only, shared-by-every-user files: unlinking one
    because a single user tidied up their workspace destroys the sample
    for the whole deployment, including everybody who signs up later. The
    caller still deletes the row — only the file survives.
    """
    uri = upload_uri(config)
    if not uri:
        return
    p = local_file(uri)
    if p is not None:
        if owned_by_this_deployment(p):
            p.unlink(missing_ok=True)
        return

    from pycaret_server.storage import get_object_store

    try:
        get_object_store().delete(uri)
    except Exception:  # noqa: BLE001
        pass
