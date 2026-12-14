"""Plan-aware caps for images, and the ingest concurrency gate."""

from __future__ import annotations

import os
import re
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from pycaret_server.config import get_settings
from pycaret_server.images.errors import ImageError
from pycaret_server.images.ingest import IngestLimits


def workspace_caps(db: Any, workspace_id: str) -> dict[str, int]:
    """``max_images``, ``max_zip_bytes`` and ``embed_seconds`` for a workspace.

    A plan value, when billing sets one, is capped by the operator's setting
    so an env override always wins downwards.
    """
    from pycaret_server.billing.plans import _workspace_limits

    s = get_settings()
    _plan, lim = _workspace_limits(db, workspace_id)

    def pick(plan_value: int | None, env_value: int) -> int:
        return min(plan_value, env_value) if plan_value else env_value

    return {
        "max_images": pick(lim.max_images if lim else None, s.images_max_count),
        "max_zip_bytes": pick(lim.max_image_zip_bytes if lim else None, s.images_max_zip_bytes),
        "embed_seconds": pick(lim.max_embed_seconds if lim else None, s.images_max_embed_seconds),
    }


def ingest_limits(db: Any, workspace_id: str) -> IngestLimits:
    s = get_settings()
    caps = workspace_caps(db, workspace_id)
    return IngestLimits(
        max_images=caps["max_images"],
        max_image_bytes=s.images_max_image_bytes,
        max_pixels=s.images_max_pixels,
        max_uncompressed=s.images_max_uncompressed_bytes,
        # Junk entries (macOS metadata, folders) do not count as photos but are in the
        # directory: allow two entries per photo; the directory size cap still bounds it.
        max_entries=min(s.images_max_zip_entries, 2 * caps["max_images"] + 2_000),
        max_ratio=s.images_max_ratio,
        max_classes=s.images_max_classes,
        max_total_pixels=s.images_max_total_pixels,
        max_seconds=float(s.images_ingest_seconds),
        max_output_bytes=s.images_max_staging_bytes,
    )


# Ingest slots. On Linux each slot is a numbered lock file in the artifact
# directory held with ``flock``: every process of this host (several API
# workers, a worker) sees the same locks, the kernel drops a lock when its
# holder dies (no stale slot to sweep, no slot freed under a running upload),
# and taking one is atomic. Three kinds are taken together: one of the global
# slots, one of the workspace's, and the person's own, so two accounts cannot
# hold every slot. Other systems (development hosts) fall back to a process
# local counter with the same limits. Slots are per host, not per cluster.
try:
    import fcntl
except ImportError:  # pragma: no cover - Windows
    fcntl = None  # type: ignore[assignment]

_lock = threading.Lock()
_local: dict[str, int] = {}


def _slot_dir() -> Path:
    d = Path(get_settings().artifact_dir) / ".image-slots"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _busy() -> ImageError:
    return ImageError(
        "image_ingest_busy",
        "other image uploads are being processed; try again in a minute",
        status=429,
    )


def _safe(value: str) -> str:
    return re.sub(r"[^A-Za-z0-9-]", "", str(value))[:64] or "x"


def _take(directory: Path, prefix: str, count: int) -> tuple[int, Path] | None:
    """Lock the first free ``<prefix>-<i>.lock`` file (``i < count``); (fd, path) or None.

    The holder unlinks the file before it lets go (``_release``), so no lock files pile
    up. A file that was unlinked between our ``open`` and our ``flock`` is a stale inode
    nobody else will ever see: ``st_nlink == 0`` says so and we open again.
    """
    for i in range(count):
        path = directory / f"{prefix}-{i}.lock"
        for _attempt in range(5):
            fd = os.open(path, os.O_CREAT | os.O_RDWR, 0o600)
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)  # type: ignore[union-attr]
            except OSError:
                os.close(fd)
                break
            if os.fstat(fd).st_nlink > 0:
                return fd, path
            os.close(fd)  # unlinked under us: try again with a fresh file
    return None


def _release(fd: int, path: Path) -> None:
    try:
        path.unlink()  # while still holding the lock: waiters see nlink 0 and reopen
    except OSError:
        pass
    os.close(fd)  # closing releases the flock


@contextmanager
def ingest_slot(workspace_id: str, user_id: str | None = None) -> Iterator[None]:
    """Admit one ingest per free slot (global, workspace, person) or answer 429."""
    s = get_settings()
    if fcntl is None:
        keys = [("g", s.images_ingest_global), (f"w-{workspace_id}", s.images_ingest_per_workspace)]
        if user_id:
            keys.append((f"u-{user_id}", 1))
        with _lock:
            if any(_local.get(k, 0) >= cap for k, cap in keys):
                raise _busy()
            for k, _cap in keys:
                _local[k] = _local.get(k, 0) + 1
        try:
            yield
        finally:
            with _lock:
                for k, _cap in keys:
                    _local[k] = max(0, _local.get(k, 1) - 1)
        return
    d = _slot_dir()
    held: list[tuple[int, Path]] = []
    try:
        for prefix, cap in (
            ("global", s.images_ingest_global),
            (f"ws-{_safe(workspace_id)}", s.images_ingest_per_workspace),
            *([(f"user-{_safe(user_id)}", 1)] if user_id else []),
        ):
            got = _take(d, prefix, cap)
            if got is None:
                raise _busy()
            held.append(got)
        yield
    finally:
        for fd, path in held:
            _release(fd, path)


def sweep_slot_files() -> int:
    """Remove lock files nobody holds (left by older versions or a crash)."""
    if fcntl is None:
        return 0
    removed = 0
    # Sweeping must not create the directory: an empty ``.image-slots`` at every start
    # would show up in the artifact dir (and in backups/restores) for nothing.
    if not (Path(get_settings().artifact_dir) / ".image-slots").is_dir():
        return 0
    try:
        files = list(_slot_dir().glob("*.lock"))
    except OSError:
        return 0
    for path in files:
        try:
            fd = os.open(path, os.O_RDWR)
        except OSError:
            continue
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            os.close(fd)
            continue
        _release(fd, path)
        removed += 1
    return removed


def sweep_orphans(max_age_seconds: int = 3600) -> int:
    """Remove staging folders (``pycaret-upload-*``) a killed process left behind."""
    import shutil
    import tempfile

    removed = 0
    now = time.time()
    for d in Path(tempfile.gettempdir()).glob("pycaret-upload-*"):
        try:
            if d.is_dir() and now - d.stat().st_mtime > max_age_seconds:
                shutil.rmtree(d, ignore_errors=True)
                removed += 1
        except OSError:
            continue
    return removed
