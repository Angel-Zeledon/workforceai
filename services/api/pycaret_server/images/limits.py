"""Plan-aware caps for images, and the ingest concurrency gate."""

from __future__ import annotations

import os
import re
import threading
import time
import uuid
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
        max_entries=min(s.images_max_zip_entries, caps["max_images"] + 2_000),
        max_ratio=s.images_max_ratio,
        max_classes=s.images_max_classes,
        max_total_pixels=s.images_max_total_pixels,
        max_seconds=float(s.images_ingest_seconds),
    )


# Ingest slots are small files in the artifact directory, so every process of
# this host (several API workers, a worker running ingest) counts the same
# ones. A slot left by a crashed process goes stale after the ingest deadline.
_lock = threading.Lock()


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


@contextmanager
def ingest_slot(workspace_id: str) -> Iterator[None]:
    """Admit one ingest per free slot (per workspace and in all) or answer 429."""
    s = get_settings()
    d = _slot_dir()
    safe = re.sub(r"[^A-Za-z0-9-]", "", str(workspace_id))[:64] or "ws"
    stale_after = s.images_ingest_seconds + 300
    with _lock:
        now = time.time()
        slots = []
        for f in d.glob("*.slot"):
            try:
                if now - f.stat().st_mtime > stale_after:
                    f.unlink(missing_ok=True)
                else:
                    slots.append(f.name)
            except OSError:
                continue
        mine = sum(1 for n in slots if n.startswith(f"{safe}__"))
        if mine >= s.images_ingest_per_workspace or len(slots) >= s.images_ingest_global:
            raise _busy()
        slot = d / f"{safe}__{uuid.uuid4().hex}.slot"
        fd = os.open(slot, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        os.close(fd)
    try:
        yield
    finally:
        slot.unlink(missing_ok=True)
