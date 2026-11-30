"""Decode, validate and normalise one untrusted image.

Format comes from the magic bytes, never from a name or a client MIME type.
Every accepted image is fully decoded once under a pixel cap, then
re-encoded as a plain RGB JPEG: EXIF and every other metadata block are gone,
orientation is applied, and anything past ``MAX_SIDE`` is scaled down.
"""

from __future__ import annotations

import hashlib
import io
import threading
from dataclasses import dataclass
from typing import Any

MAX_SIDE = 1024
JPEG_QUALITY = 90
ALLOWED_EXTENSIONS = frozenset({".jpg", ".jpeg", ".png", ".webp"})


def sniff_format(head: bytes) -> str | None:
    """``jpeg`` | ``png`` | ``webp`` from the first bytes, else ``None``."""
    if head[:3] == b"\xff\xd8\xff":
        return "jpeg"
    if head[:8] == b"\x89PNG\r\n\x1a\n":
        return "png"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "webp"
    return None


@dataclass
class NormalizedImage:
    data: bytes  # re-encoded JPEG
    sha256: str
    width: int
    height: int
    orig_format: str
    orig_width: int
    orig_height: int


class BadImage(Exception):
    """The bytes are not an acceptable image; ``reason`` is a stable key."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


def _pil() -> Any:
    try:
        from PIL import Image
    except ImportError as exc:  # pragma: no cover - image ships Pillow
        from pycaret_server.images.errors import ImageError

        raise ImageError(
            "images_runtime_missing",
            "image support needs the Pillow library, which is not installed",
            status=503,
        ) from exc
    return Image


_PIL_LOCK = threading.Lock()


def normalize_image(data: bytes, *, max_pixels: int, max_bytes: int) -> NormalizedImage:
    """Validate ``data`` and return the sanitised JPEG. Raises :class:`BadImage`."""
    if len(data) > max_bytes:
        raise BadImage("too_large")
    fmt = sniff_format(data[:16])
    if fmt is None:
        raise BadImage("unsupported_format")
    Image = _pil()
    # Pillow keeps its pixel limit in a module global; set it for this decode
    # only and put the previous value back, so other Pillow users in the
    # process (plots, exports) keep theirs. A bomb past twice this raises
    # DecompressionBombError by itself.
    with _PIL_LOCK:
        previous = Image.MAX_IMAGE_PIXELS
        Image.MAX_IMAGE_PIXELS = max_pixels
        try:
            return _decode(Image, data, fmt, max_pixels)
        finally:
            Image.MAX_IMAGE_PIXELS = previous


def _decode(Image: Any, data: bytes, fmt: str, max_pixels: int) -> NormalizedImage:
    try:
        with Image.open(io.BytesIO(data), formats=["JPEG", "PNG", "WEBP"]) as im:
            if (im.format or "").lower() != fmt:
                raise BadImage("unsupported_format")
            ow, oh = im.size
            if ow < 1 or oh < 1:
                raise BadImage("unreadable")
            if ow * oh > max_pixels:
                raise BadImage("too_many_pixels")
            im.load()
            from PIL import ImageOps

            im = ImageOps.exif_transpose(im)
            if im.mode in ("RGBA", "LA") or (im.mode == "P" and "transparency" in im.info):
                rgba = im.convert("RGBA")
                bg = Image.new("RGB", rgba.size, (255, 255, 255))
                bg.paste(rgba, mask=rgba.getchannel("A"))
                im = bg
            elif im.mode != "RGB":
                im = im.convert("RGB")
            if max(im.size) > MAX_SIDE:
                im.thumbnail((MAX_SIDE, MAX_SIDE), Image.Resampling.LANCZOS)
            out = io.BytesIO()
            im.save(out, format="JPEG", quality=JPEG_QUALITY)
            w, h = im.size
    except BadImage:
        raise
    except Image.DecompressionBombError as exc:
        raise BadImage("too_many_pixels") from exc
    except Exception as exc:  # noqa: BLE001 - any decoder failure is "unreadable"
        raise BadImage("unreadable") from exc
    blob = out.getvalue()
    return NormalizedImage(
        data=blob,
        sha256=hashlib.sha256(blob).hexdigest(),
        width=w,
        height=h,
        orig_format=fmt,
        orig_width=ow,
        orig_height=oh,
    )
