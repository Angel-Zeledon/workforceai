"""Frames of the co-editing socket (JSON text frames; CRDT updates travel as base64).

Client -> server
    ``hello``     ``{ticket, since, epoch}``                first frame; ``since`` = last seq applied
    ``update``    ``{u}``                                    a CRDT update (editors only)
    ``presence``  ``{p}``                                    cursor / selection / active cell (ephemeral)
    ``compact``   ``{upto, u}``                              full state that includes every update <= ``upto``
    ``ping``

Server -> client
    ``ready``     ``{you, epoch, reset, seq, snapshot, updates, peers, seed, leader, limits}``
    ``update``    ``{seq, u, by}``       ``ack`` ``{seq, compact?}``
    ``presence``  ``{conn, p}``          ``join`` / ``leave`` ``{peer}``     ``role`` ``{role}``
    ``comments``  ``{}``  (refetch)      ``saved`` ``{version}``              ``pong``
    ``error``     ``{code, message, fatal}``

The server never decodes an update: it orders, stores and forwards bytes. Everything else (who
you are, your colour, whether you may write) is decided here, never taken from the client.
"""

from __future__ import annotations

import base64
import binascii
import json
from typing import Any

CLIENT_TYPES = ("hello", "update", "presence", "compact", "ping")
MAX_PRESENCE_BYTES = 2048
PRESENCE_KEYS = ("cell", "anchor", "head", "typing", "kind")
PALETTE = (
    "#e4572e", "#17bebb", "#ffc914", "#76b041", "#8d6ae0", "#e56399",
    "#2e86ab", "#f18f01", "#6a994e", "#bc4b51", "#5b8e7d", "#a06cd5",
)  # fmt: skip


class FrameError(ValueError):
    """A frame that is not acceptable; ``code`` is a stable machine code."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def parse(text: str, max_bytes: int) -> dict[str, Any]:
    if len(text) > max_bytes * 2:  # base64 inflates by a third: a cheap bound before decoding anything
        raise FrameError("collab_frame_too_large")
    try:
        frame = json.loads(text)
    except ValueError as exc:
        raise FrameError("collab_bad_frame") from exc
    if not isinstance(frame, dict) or frame.get("t") not in CLIENT_TYPES:
        raise FrameError("collab_bad_frame")
    return frame


def decode_bytes(value: Any, max_bytes: int) -> bytes:
    if not isinstance(value, str) or not value:
        raise FrameError("collab_bad_frame")
    if len(value) > (max_bytes * 4) // 3 + 8:
        raise FrameError("collab_frame_too_large")
    try:
        raw = base64.b64decode(value, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise FrameError("collab_bad_frame") from exc
    if len(raw) > max_bytes:
        raise FrameError("collab_frame_too_large")
    return raw


def encode_bytes(raw: bytes) -> str:
    return base64.b64encode(raw).decode("ascii")


def clean_presence(p: Any) -> dict[str, Any] | None:
    """Only the known keys, with plain types; ``None`` clears the peer's cursor."""
    if p is None:
        return None
    if not isinstance(p, dict):
        raise FrameError("collab_bad_frame")
    out: dict[str, Any] = {}
    for key in PRESENCE_KEYS:
        v = p.get(key)
        if v is None:
            continue
        if key in ("cell", "kind"):
            if not isinstance(v, str) or len(v) > 64:
                raise FrameError("collab_bad_frame")
        elif key in ("anchor", "head"):
            if isinstance(v, bool) or not isinstance(v, int) or v < 0 or v > 10_000_000:
                raise FrameError("collab_bad_frame")
        elif key == "typing":
            v = bool(v)
        out[key] = v
    if len(json.dumps(out)) > MAX_PRESENCE_BYTES:
        raise FrameError("collab_bad_frame")
    return out


def color_for(user_id: str) -> str:
    h = 0
    for ch in user_id:
        h = (h * 131 + ord(ch)) & 0xFFFFFFFF
    return PALETTE[h % len(PALETTE)]


def dump(frame: dict[str, Any]) -> str:
    return json.dumps(frame, separators=(",", ":"))
