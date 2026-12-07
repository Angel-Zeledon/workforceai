"""Serving-time image handling: parse a request, sanitise, embed in a bounded pool.

The embedding runs inside the API process on a small thread pool. Admission is
bounded (workers + a short queue); past it a request is answered 429 instead of
piling up behind a model that is already busy on every core.
"""

from __future__ import annotations

import base64
import binascii
import threading
import time
from collections.abc import Iterator
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any

from pycaret_server.config import get_settings
from pycaret_server.images.errors import ImageError
from pycaret_server.images.sniff import BadImage, normalize_image


@dataclass
class PredictImage:
    name: str
    data: bytes


_pool_lock = threading.Lock()
_pool: ThreadPoolExecutor | None = None
_slots: threading.BoundedSemaphore | None = None


def _get_pool() -> tuple[ThreadPoolExecutor, threading.BoundedSemaphore]:
    global _pool, _slots
    with _pool_lock:
        if _pool is None or _slots is None:
            s = get_settings()
            _pool = ThreadPoolExecutor(
                max_workers=s.images_predict_threads, thread_name_prefix="pyc-imgpred"
            )
            _slots = threading.BoundedSemaphore(s.images_predict_threads + s.images_predict_queue)
        return _pool, _slots


def reset_pool() -> None:
    """For tests."""
    global _pool, _slots
    with _pool_lock:
        if _pool is not None:
            _pool.shutdown(wait=False)
        _pool, _slots = None, None


def _busy(status: int = 429) -> ImageError:
    return ImageError(
        "image_predict_busy",
        "the server is busy classifying other images; try again in a moment",
        status=status,
    )


@contextmanager
def admission() -> Iterator[None]:
    """One place in the bounded line (workers + queue), taken before the body is read."""
    _pool, slots = _get_pool()
    if not slots.acquire(blocking=False):
        raise _busy()
    try:
        yield
    finally:
        slots.release()


def run_bounded(fn: Any, *args: Any, timeout: float = 60.0) -> Any:
    """Run ``fn(*args, deadline)`` on the pool; a late answer cancels the work.

    ``fn`` checks ``deadline`` (a ``time.monotonic()`` value) between images, so
    a request that nobody waits for any more stops instead of holding a thread.
    """
    pool, _slots = _get_pool()
    deadline = time.monotonic() + timeout
    fut: Future = pool.submit(fn, *args, deadline)
    try:
        return fut.result(timeout=timeout)
    except TimeoutError as exc:
        fut.cancel()
        raise _busy(503) from exc


def decode_b64(value: str, max_bytes: int) -> bytes:
    if value.startswith("data:"):
        _head, _, value = value.partition(",")
    value = value.strip()
    if len(value) > max_bytes * 4 // 3 + 16:
        raise ImageError(
            "image_predict_body_too_large",
            "an image is larger than the allowed size",
            status=413,
            cap_mb=max_bytes // (1024 * 1024),
        )
    try:
        return base64.b64decode(value, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ImageError(
            "image_payload_invalid", "an image is not valid base64 text", status=422
        ) from exc


def images_from_json(body: Any, max_bytes: int, max_images: int) -> list[PredictImage]:
    """``{"images": [{"base64": ..., "name": ...} | "<base64>"]}`` or ``{"image": ...}``."""
    if not isinstance(body, dict):
        raise ImageError("image_payload_invalid", "the body must be a JSON object", status=422)
    raw = body.get("images")
    if raw is None and "image" in body:
        raw = [body["image"]]
    if not isinstance(raw, list) or not raw:
        raise ImageError("image_predict_no_images", "send at least one image", status=422)
    if len(raw) > max_images:
        raise ImageError(
            "image_predict_over_limit",
            f"at most {max_images} images per request",
            status=413,
            cap=max_images,
        )
    out: list[PredictImage] = []
    for i, item in enumerate(raw):
        if isinstance(item, str):
            name, text = f"image-{i}", item
        elif isinstance(item, dict):
            text = item.get("base64") or item.get("data") or item.get("image")
            name = str(item.get("name") or f"image-{i}")[:120]
        else:
            text, name = None, f"image-{i}"
        if not isinstance(text, str):
            raise ImageError("image_payload_invalid", "an image has no base64 text", status=422)
        out.append(PredictImage(name=name, data=decode_b64(text, max_bytes)))
    return out


def sanitise(
    items: list[PredictImage], deadline: float | None = None
) -> list[tuple[PredictImage, Any]]:
    """Validate each image like ingest does; raise a coded 422 naming the file."""
    s = get_settings()
    out = []
    for it in items:
        if deadline is not None and time.monotonic() > deadline:
            raise _busy(503)
        try:
            out.append(
                (
                    it,
                    normalize_image(
                        it.data,
                        max_pixels=s.images_predict_max_pixels,
                        max_bytes=s.images_max_image_bytes,
                    ),
                )
            )
        except BadImage as bad:
            raise ImageError(
                "image_invalid",
                f"{it.name!r} is not a usable image ({bad.reason})",
                status=422,
                name=it.name,
                reason=bad.reason,
            ) from bad
    return out


def embed_rows(
    items: list[PredictImage], info: dict[str, Any], deadline: float | None = None
) -> list[dict[str, Any]]:
    """Feature rows (``image_sha256`` + ``emb_*``) for the images, in order."""
    from pycaret_server.images.embedder import decode_jpeg, get_embedder
    from pycaret_server.images.features import SHA_COLUMN, feature_columns

    emb = get_embedder()
    if emb.info.sha256 != info.get("model_sha256"):
        raise ImageError(
            "image_model_mismatch",
            "this classifier was trained with a different image model than the one installed",
            status=409,
        )
    clean = sanitise(items, deadline)
    import numpy as np

    batch = np.stack([decode_jpeg(n.data) for _it, n in clean])
    vecs = emb.embed_arrays(batch)
    cols = feature_columns(emb.info.dim)
    rows = []
    for (_it, n), v in zip(clean, vecs, strict=True):
        row: dict[str, Any] = {SHA_COLUMN: n.sha256}
        row.update({c: float(f"{x:.5g}") for c, x in zip(cols, v.tolist(), strict=True)})
        rows.append(row)
    return rows
