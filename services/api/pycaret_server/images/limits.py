"""Plan-aware caps for images, and the ingest concurrency gate."""

from __future__ import annotations

import threading
from collections import defaultdict
from collections.abc import Iterator
from contextlib import contextmanager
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
    )


_lock = threading.Lock()
_active: dict[str, int] = defaultdict(int)
_total = 0


@contextmanager
def ingest_slot(workspace_id: str) -> Iterator[None]:
    """Admit one ingest per free slot (per workspace and global) or answer 429."""
    global _total
    s = get_settings()
    with _lock:
        if _active[workspace_id] >= s.images_ingest_per_workspace or (
            _total >= s.images_ingest_global
        ):
            raise ImageError(
                "image_ingest_busy",
                "other image uploads are being processed; try again in a minute",
                status=429,
            )
        _active[workspace_id] += 1
        _total += 1
    try:
        yield
    finally:
        with _lock:
            _active[workspace_id] -= 1
            _total -= 1
            if _active[workspace_id] <= 0:
                _active.pop(workspace_id, None)
