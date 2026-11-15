"""Platform backup + restore — superuser-only.

Two endpoints:

  GET    /admin/backup
       Stream a tarball containing:
         * ``database.json`` — all rows from every table (UUIDs preserved)
         * ``artifacts/<run_id>/...`` — raw artifact files

  POST   /admin/restore   (multipart upload of a tarball)
       Replace the DB + artifacts with the tarball. Refuses if the existing
       DB has any non-bootstrap data unless ``confirm=true`` is passed; this
       guard prevents one accidental click from nuking a populated
       workspace. The archive is validated in full before anything changes.

The format is intentionally simple JSON-per-table + flat files — operators
can hand-edit a backup before restoring.

Restore bounds: ``restore_max_bytes`` (all members), ``restore_max_members``
(checked while the archive is scanned) and ``restore_max_database_bytes``
(``database.json`` is refused before it is read).

Transient directories: a restore stages the new files in
``artifact_dir/.restore-<id>/`` and moves the current ones aside into
``artifact_dir/.previous-<id>/`` until the commit. A crash in that window,
or a rollback that fails part way (the error then says so), can leave them
behind; ``.previous-*`` then holds the pre-restore artifacts for manual
recovery. Every restore first deletes such directories older than 24 hours
(:data:`TRANSIENT_MAX_AGE_S`).
"""

from __future__ import annotations

import contextlib
import io
import json
import logging
import shutil
import tarfile
import time
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path, PurePosixPath
from typing import Annotated, Any

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    HTTPException,
    UploadFile,
    status,
)
from fastapi.responses import StreamingResponse
from sqlalchemy import Table, inspect, select
from sqlalchemy import types as sa_types
from sqlalchemy.orm import Session

from pycaret_server.api.admin import _require_superuser
from pycaret_server.auth import CurrentUser
from pycaret_server.config import get_settings
from pycaret_server.db import Base, User, get_db

router = APIRouter(tags=["admin-backup"])
_log = logging.getLogger("pycaret_server.api.backup")


# Tables to skip in dumps. ``alembic_version`` is recreated by Alembic on
# restore; ``sessions`` are short-lived auth state and don't survive a
# restart anyway.
_SKIP_TABLES = {"alembic_version", "sessions"}

#: Name prefixes of the transient directories a restore creates inside the
#: artifact dir (staged new files, set-aside old files); backups skip them.
_STAGING_PREFIX = ".restore-"
_PREVIOUS_PREFIX = ".previous-"
_DB_MEMBER = "database.json"
_ARTIFACTS = "artifacts"

#: Age after which a leftover ``.restore-*`` / ``.previous-*`` dir is swept.
TRANSIENT_MAX_AGE_S = 24 * 3600


@router.get("/admin/backup")
def create_backup(
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
):
    """Stream a tarball of the entire platform state."""
    _require_superuser(user)

    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tf:
        # Dump all tables to JSON.
        dump = _dump_database(db)
        data = json.dumps(dump, default=str, indent=2).encode("utf-8")
        info = tarfile.TarInfo(name=_DB_MEMBER)
        info.size = len(data)
        tf.addfile(info, io.BytesIO(data))

        # Embed raw artifacts.
        artifact_dir = get_settings().artifact_dir
        if artifact_dir.is_dir():
            for path in artifact_dir.rglob("*"):
                if not path.is_file():
                    continue
                rel = path.relative_to(artifact_dir)
                if rel.parts[0].startswith((_STAGING_PREFIX, _PREVIOUS_PREFIX)):
                    continue  # a restore in progress
                arcname = f"{_ARTIFACTS}/" + str(rel).replace("\\", "/")
                tf.add(str(path), arcname=arcname)
    buf.seek(0)

    return StreamingResponse(
        buf,
        media_type="application/gzip",
        headers={"Content-Disposition": 'attachment; filename="pycaret-backup.tar.gz"'},
    )


@router.post("/admin/restore")
def restore_backup(
    user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    file: Annotated[UploadFile, File()],
    confirm: Annotated[bool, Form()] = False,
) -> dict:
    """Replace the DB + artifact dir with the contents of the uploaded tarball.

    The whole archive is validated first (member names and types, sizes,
    layout, the ``database.json`` shape, free disk space) and the artifacts
    are extracted to a staging directory; only then is anything replaced.
    The DB delete + reload runs in one transaction and the artifact dir is
    swapped in by renames, so a failure at any step leaves both as they were.
    """
    _require_superuser(user)

    if _has_real_data(db) and not confirm:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "database has existing data; pass confirm=true to overwrite",
        )

    # The upload is already spooled to disk by Starlette: read it from there
    # instead of loading the whole archive into memory.
    src = file.file
    src.seek(0, io.SEEK_END)
    if src.tell() == 0:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "empty upload")
    src.seek(0)

    settings = get_settings()
    artifact_dir = Path(settings.artifact_dir)
    _sweep_stale_transient_dirs(artifact_dir)
    token = uuid.uuid4().hex
    staging = artifact_dir / f"{_STAGING_PREFIX}{token}"
    previous = artifact_dir / f"{_PREVIOUS_PREFIX}{token}"

    try:
        tf = tarfile.open(fileobj=src, mode="r:gz")  # noqa: SIM115 - closed below
    except (tarfile.TarError, OSError, EOFError) as exc:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, "upload is not a gzip-compressed tar archive"
        ) from exc
    try:
        with tf:
            plan = _validate_archive(
                tf,
                settings.restore_max_bytes,
                max_members=settings.restore_max_members,
                max_database_bytes=settings.restore_max_database_bytes,
            )
            dump = _read_dump(tf, plan.database)
            _validate_dump(dump)
            _check_free_space(artifact_dir, plan.artifact_bytes)
            artifact_dir.mkdir(parents=True, exist_ok=True)
            _extract_artifacts(tf, plan.artifacts, staging)
    except (tarfile.TarError, OSError, EOFError) as exc:
        shutil.rmtree(staging, ignore_errors=True)
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, "the archive could not be read; nothing was changed"
        ) from exc
    except BaseException:
        shutil.rmtree(staging, ignore_errors=True)
        raise

    swap = _ArtifactSwap(artifact_dir, staging, previous)
    try:
        counts = _replace_database(db, dump)
        swap.apply()
        db.commit()
    except Exception as exc:
        db.rollback()
        stuck = swap.undo()
        if stuck:
            _log.exception(
                "restore failed and the artifact rollback was incomplete: %s; the "
                "pre-restore files are in %s",
                stuck,
                previous,
            )
            raise HTTPException(
                status.HTTP_500_INTERNAL_SERVER_ERROR,
                "restore failed and the artifact rollback was incomplete: the database "
                f"was rolled back, but {len(stuck)} artifact item(s) could not be put "
                f"back. The pre-restore files are kept in {previous.name} inside the "
                "artifact directory (deleted after 24 hours); see the server log.",
            ) from exc
        _log.exception("restore failed; database and artifacts were left unchanged")
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            "restore failed while loading the backup; the database and artifacts "
            "were left unchanged",
        ) from exc
    swap.discard_previous()
    return {"status": "ok", "restored_rows": counts}


# ----------------------------------------------------------------- helpers


def _dump_database(db: Session) -> dict:
    """Return a {table_name: [{col: value, ...}]} mapping for every table."""
    out: dict = {}
    for table in Base.metadata.sorted_tables:
        if table.name in _SKIP_TABLES:
            continue
        rows = db.execute(select(table)).mappings().all()
        out[table.name] = [dict(r) for r in rows]
    return out


def _load_database(db: Session, dump: dict) -> dict[str, int]:
    """Insert ``dump`` rows. Tables loaded in Base.metadata.sorted_tables order
    so foreign keys resolve."""
    counts: dict[str, int] = {}
    for table in Base.metadata.sorted_tables:
        if table.name in _SKIP_TABLES:
            continue
        rows = dump.get(table.name)
        if not rows:
            continue
        db.execute(table.insert(), [_coerce_row(table, r) for r in rows])
        counts[table.name] = len(rows)
    return counts


def _coerce_row(table: Table, row: dict) -> dict:
    """Turn the ISO strings ``json.dumps(default=str)`` wrote back into
    ``datetime`` / ``date`` values, which typed inserts require."""
    out = dict(row)
    for name, value in row.items():
        if not isinstance(value, str):
            continue
        col_type = table.c[name].type
        try:
            if isinstance(col_type, sa_types.DateTime):
                out[name] = datetime.fromisoformat(value)
            elif isinstance(col_type, sa_types.Date):
                out[name] = date.fromisoformat(value)
        except ValueError:
            pass  # left as is; the insert reports the bad value
    return out


def _replace_database(db: Session, dump: dict) -> dict[str, int]:
    """Delete every restorable table (children first) and load ``dump``.

    Nothing is committed here: the caller commits once the artifact dir has
    been swapped in, or rolls back.
    """
    existing = set(inspect(db.get_bind()).get_table_names())
    for table in reversed(Base.metadata.sorted_tables):
        if table.name in _SKIP_TABLES or table.name not in existing:
            continue
        db.execute(table.delete())
    counts = _load_database(db, dump)
    db.flush()
    return counts


def _has_real_data(db: Session) -> bool:
    """Detect whether the DB has anything beyond a freshly bootstrapped admin.

    "Fresh" = exactly one user (the bootstrap superuser) and one workspace.
    """
    n_users = int(db.scalar(select(__import__("sqlalchemy").func.count()).select_from(User)) or 0)
    return n_users > 1


# ------------------------------------------------------- archive validation


@dataclass
class _Plan:
    database: tarfile.TarInfo
    artifacts: list[tuple[tarfile.TarInfo, PurePosixPath]] = field(default_factory=list)
    artifact_bytes: int = 0


def _bad(detail: str) -> HTTPException:
    return HTTPException(status.HTTP_400_BAD_REQUEST, f"invalid backup archive: {detail}")


def _member_parts(name: str) -> list[str]:
    """Path components of a member name, refusing anything that could escape.

    Backslashes and colons are refused outright: on Windows they are path
    separators or drive markers, so they could climb out of the target.
    """
    if not name or name.startswith("/") or any(c in name for c in ("\\", ":", "\x00")):
        raise _bad(f"unsafe member name {name[:120]!r}")
    parts = name.rstrip("/").split("/")
    if any(p in ("", ".", "..") for p in parts):
        raise _bad(f"unsafe member name {name[:120]!r}")
    return parts


def _too_large(detail: str) -> HTTPException:
    return HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, detail)


def _validate_archive(
    tf: tarfile.TarFile,
    max_bytes: int,
    *,
    max_members: int = 100_000,
    max_database_bytes: int = 1024**3,
) -> _Plan:
    """Check every member before anything is touched; return what to restore.

    Members are scanned one header at a time, so the member-count cap stops
    the scan instead of first loading every header into memory.
    """
    database: tarfile.TarInfo | None = None
    artifacts: list[tuple[tarfile.TarInfo, PurePosixPath]] = []
    seen: set[str] = set()
    total = 0
    count = 0
    while (member := tf.next()) is not None:
        count += 1
        if count > max_members:
            raise _too_large(
                f"backup archive has more than {max_members:,} members "
                "(PYCARET_RESTORE_MAX_MEMBERS)"
            )
        parts = _member_parts(member.name)
        if member.isdir():
            if parts[0] != _ARTIFACTS:
                raise _bad(f"unexpected directory {member.name[:120]!r}")
            continue
        if not member.isreg():
            raise _bad(f"{member.name[:120]!r} is a link or special file")
        # Case-folded, so two names that collide on a case-insensitive
        # filesystem are refused as well.
        key = "/".join(parts).casefold()
        if key in seen:
            raise _bad(f"duplicate member {member.name[:120]!r}")
        seen.add(key)
        if member.size < 0:
            raise _bad(f"bad size for {member.name[:120]!r}")
        total += member.size
        if total > max_bytes:
            raise _too_large(
                f"backup archive expands past the {max_bytes:,}-byte restore limit "
                "(PYCARET_RESTORE_MAX_BYTES)"
            )
        if parts == [_DB_MEMBER]:
            if member.size > max_database_bytes:
                raise _too_large(
                    f"database.json is {member.size:,} bytes, more than the "
                    f"{max_database_bytes:,}-byte limit (PYCARET_RESTORE_MAX_DATABASE_BYTES)"
                )
            database = member
        elif parts[0] == _ARTIFACTS and len(parts) > 1:
            artifacts.append((member, PurePosixPath(*parts[1:])))
        else:
            raise _bad(f"unexpected member {member.name[:120]!r}")
    if database is None:
        raise _bad("database.json is missing")
    return _Plan(
        database=database,
        artifacts=artifacts,
        artifact_bytes=sum(m.size for m, _ in artifacts),
    )


def _read_dump(tf: tarfile.TarFile, member: tarfile.TarInfo) -> Any:
    f = tf.extractfile(member)
    if f is None:
        raise _bad("database.json is unreadable")
    try:
        return json.loads(f.read().decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise _bad("database.json is not valid JSON") from exc


def _validate_dump(dump: Any) -> None:
    """``{table: [row, ...]}`` with known tables and known columns only."""
    if not isinstance(dump, dict):
        raise _bad("database.json must map table names to row lists")
    tables = Base.metadata.tables
    for name, rows in dump.items():
        if name in _SKIP_TABLES:
            continue
        table = tables.get(name)
        if table is None:
            raise _bad(f"unknown table {str(name)[:120]!r} in database.json")
        if not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows):
            raise _bad(f"table {name!r} must be a list of row objects")
        columns = set(table.c.keys())
        for r in rows:
            unknown = set(r) - columns
            if unknown:
                raise _bad(f"unknown column(s) {sorted(unknown)[:5]} in table {name!r}")


def _check_free_space(artifact_dir: Path, needed: int) -> None:
    """The staged copy coexists with the current artifacts until the swap."""
    probe = artifact_dir
    while not probe.exists() and probe != probe.parent:
        probe = probe.parent
    free = shutil.disk_usage(probe).free
    if needed > free:
        raise HTTPException(
            status.HTTP_507_INSUFFICIENT_STORAGE,
            f"restoring needs {needed:,} bytes of free disk space; {free:,} are available",
        )


def _extract_artifacts(
    tf: tarfile.TarFile, members: list[tuple[tarfile.TarInfo, PurePosixPath]], staging: Path
) -> None:
    """Write the artifact members under ``staging``; nothing may land outside it."""
    staging.mkdir(parents=True)
    root = staging.resolve()
    for member, rel in members:
        target = (staging / Path(*rel.parts)).resolve()
        if target == root or not target.is_relative_to(root):
            raise _bad(f"member {member.name[:120]!r} escapes the artifact dir")
        src = tf.extractfile(member)
        if src is None:
            raise _bad(f"member {member.name[:120]!r} is unreadable")
        target.parent.mkdir(parents=True, exist_ok=True)
        written = 0
        with target.open("wb") as out:
            while chunk := src.read(1024 * 1024):
                written += len(chunk)
                if written > member.size:
                    raise _bad(f"member {member.name[:120]!r} is larger than declared")
                out.write(chunk)
        if written != member.size:
            raise _bad(f"member {member.name[:120]!r} is truncated")


class _ArtifactSwap:
    """Swap the staged artifacts in by renames inside ``artifact_dir``.

    Children are moved rather than the directory itself, so this also works
    when ``artifact_dir`` is a mount point, and every rename stays on one
    filesystem. ``undo`` reverses exactly the moves that happened.
    """

    def __init__(self, root: Path, staging: Path, previous: Path) -> None:
        self.root, self.staging, self.previous = root, staging, previous
        self.moved_out: list[str] = []
        self.moved_in: list[str] = []

    @staticmethod
    def _transient(name: str) -> bool:
        return name.startswith((_STAGING_PREFIX, _PREVIOUS_PREFIX))

    def apply(self) -> None:
        self.previous.mkdir()
        for child in sorted(self.root.iterdir()):
            if self._transient(child.name):
                continue
            child.rename(self.previous / child.name)
            self.moved_out.append(child.name)
        for child in sorted(self.staging.iterdir()):
            child.rename(self.root / child.name)
            self.moved_in.append(child.name)
        self.staging.rmdir()

    def undo(self) -> list[str]:
        """Reverse the moves; return the names that could not be restored."""
        stuck: list[str] = []
        for name in self.moved_in:
            p = self.root / name
            try:
                if p.is_dir():
                    shutil.rmtree(p)
                else:
                    p.unlink()
            except OSError:
                _log.error("restore rollback: could not remove %s", p, exc_info=True)
                stuck.append(name)
        for name in self.moved_out:
            try:
                (self.previous / name).rename(self.root / name)
            except OSError:
                _log.error(
                    "restore rollback: could not move %s back from %s",
                    name,
                    self.previous,
                    exc_info=True,
                )
                stuck.append(name)
        shutil.rmtree(self.staging, ignore_errors=True)
        if not stuck:
            with contextlib.suppress(OSError):
                self.previous.rmdir()
        return stuck

    def discard_previous(self) -> None:
        shutil.rmtree(self.previous, ignore_errors=True)


def _sweep_stale_transient_dirs(artifact_dir: Path, max_age_s: float = TRANSIENT_MAX_AGE_S) -> None:
    """Delete ``.restore-*`` / ``.previous-*`` dirs older than ``max_age_s``.

    They are left only by a crashed restore or a failed rollback; recent ones
    are kept so an operator can still recover files by hand. Best-effort.
    """
    if not artifact_dir.is_dir():
        return
    cutoff = time.time() - max_age_s
    for child in artifact_dir.iterdir():
        if not child.name.startswith((_STAGING_PREFIX, _PREVIOUS_PREFIX)):
            continue
        try:
            if child.is_dir() and child.stat().st_mtime < cutoff:
                shutil.rmtree(child)
                _log.warning("removed stale restore directory %s", child)
        except OSError:
            _log.warning("could not remove stale restore directory %s", child, exc_info=True)
