"""Read the multipart body of an image upload ourselves, after authentication.

FastAPI parses a declared ``File()`` parameter before it resolves the
dependencies that authenticate the caller, so a route that declares one would
spool a stranger's body to disk first. The upload route therefore declares no
body at all and calls :func:`read_upload` once the caller is known and the
size is checked: the ZIP part is streamed into the staging file with a byte cap
enforced while it arrives, the labels CSV and the text fields are kept in
memory with small caps, and anything else is thrown away.

The parser is bounded on every axis a hostile body could use: header bytes per
part, number of parts, one ``file`` part, a fixed set of field names, and
read deadlines (an idle gap and a floor on the transfer rate) so a client that
trickles gives the shared slot back. Disk writes happen on a worker thread,
not on the event loop.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import anyio
from fastapi import Request, status

from pycaret_server.config import get_settings
from pycaret_server.errors import ApiError

try:  # same import dance as Starlette's own form parser
    import python_multipart as multipart
    from python_multipart.multipart import parse_options_header
except ImportError:  # pragma: no cover - older python-multipart
    import multipart  # type: ignore[no-redef]
    from multipart.multipart import parse_options_header  # type: ignore[no-redef]

MAX_LABELS_BYTES = 5 * 1024 * 1024
MAX_FIELD_BYTES = 64 * 1024
MAX_HEADER_BYTES = 16 * 1024  # all headers of one part together
MAX_PARTS = 8
KNOWN_FIELDS = frozenset({"file", "labels", "name", "description"})
#: Room for the labels CSV, the text fields and the multipart framing.
BODY_OVERHEAD = MAX_LABELS_BYTES + 256 * 1024


@dataclass
class UploadForm:
    fields: dict[str, str] = field(default_factory=dict)
    file_size: int = 0
    filename: str | None = None
    labels: bytes | None = None
    has_file: bool = False


def _bad(message: str) -> ApiError:
    return ApiError(status.HTTP_400_BAD_REQUEST, "images_upload_invalid", message)


def _too_big(max_file_bytes: int) -> ApiError:
    mb = max_file_bytes // (1024 * 1024)
    return ApiError(
        status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
        "upload_exceeds_value_mb_cap",
        f"upload exceeds {mb} MB cap",
        value=mb,
    )


def _timeout() -> ApiError:
    return ApiError(
        status.HTTP_408_REQUEST_TIMEOUT,
        "images_upload_timeout",
        "the upload was too slow or stalled; try again on a faster connection",
    )


def check_declared_size(request: Request, max_file_bytes: int) -> int:
    """The Content-Length (required), refused when over the cap, before any byte is read."""
    raw = request.headers.get("content-length")
    if raw is None or not raw.isdigit():
        raise ApiError(
            status.HTTP_411_LENGTH_REQUIRED,
            "images_upload_invalid",
            "send the upload with a Content-Length header (a normal file upload does)",
        )
    declared = int(raw)
    if declared > max_file_bytes + BODY_OVERHEAD:
        raise _too_big(max_file_bytes)
    return declared


#: Rolling minimum rate: after ``RATE_GRACE`` seconds, every ``RATE_WINDOW`` seconds of the
#: upload must bring at least a quarter of the nominal minimum rate. The idle and total
#: deadlines alone let a client sending one byte every 29 s hold a slot for minutes.
RATE_GRACE = 15.0
RATE_WINDOW = 10.0


class RateFloor:
    """Rolling minimum transfer rate; ``check`` raises ``TimeoutError`` when too slow."""

    def __init__(self, min_bytes_per_s: float, now: float) -> None:
        self.rate = min_bytes_per_s
        self.start = now
        self.mark_t = now + RATE_GRACE
        self.mark_bytes = 0

    def check(self, received: int, now: float) -> None:
        if now < self.mark_t + RATE_WINDOW:
            return
        gained = received - self.mark_bytes
        if gained < self.rate * (now - self.mark_t):
            raise TimeoutError
        self.mark_t = now
        self.mark_bytes = received


async def timed_stream(request: Request, *, idle: float, total: float) -> AsyncIterator[bytes]:
    """The request body, with an idle-gap deadline and a total deadline per read.

    Raises ``TimeoutError`` when the client stalls or is too slow; the caller
    turns it into its own coded 408 so the slot it holds is released.
    """
    it = request.stream().__aiter__()
    loop = anyio.current_time
    end = loop() + total
    while True:
        left = end - loop()
        if left <= 0:
            raise TimeoutError
        try:
            with anyio.fail_after(min(idle, left)):
                chunk = await it.__anext__()
        except StopAsyncIteration:
            return
        yield chunk


async def read_upload(request: Request, zip_path: Path, *, max_file_bytes: int) -> UploadForm:
    """Stream the multipart body: ``file`` to ``zip_path``, ``labels`` and fields in memory."""
    s = get_settings()
    declared = check_declared_size(request, max_file_bytes)
    ctype = request.headers.get("content-type", "")
    main, opts = parse_options_header(ctype)
    boundary = opts.get(b"boundary")
    if main.lower() != b"multipart/form-data" or not boundary:
        raise _bad("send multipart/form-data with a file part and a name")

    form = UploadForm()
    cur: dict[str, Any] = {}
    sink: dict[str, Any] = {"fh": None, "buf": None, "kind": None, "name": ""}
    pending: list[bytes] = []  # file bytes of the chunk being parsed, written off the loop
    to_close: list[Any] = []
    parts = 0

    def on_part_begin() -> None:
        nonlocal parts
        parts += 1
        if parts > MAX_PARTS:
            raise _bad("too many parts in the form")
        cur.clear()
        cur.update(headers={}, hf=bytearray(), hv=bytearray(), size=0)
        sink.update(fh=None, buf=None, kind=None, name="")

    def _grow(kind: str, data: bytes, start: int, end: int) -> None:
        cur["size"] += end - start
        if cur["size"] > MAX_HEADER_BYTES:
            raise _bad("a header of the form is too long")
        cur[kind].extend(data[start:end])

    def on_header_field(data: bytes, start: int, end: int) -> None:
        _grow("hf", data, start, end)

    def on_header_value(data: bytes, start: int, end: int) -> None:
        _grow("hv", data, start, end)

    def on_header_end() -> None:
        cur["headers"][bytes(cur["hf"]).lower()] = bytes(cur["hv"])
        cur["hf"], cur["hv"] = bytearray(), bytearray()

    def on_headers_finished() -> None:
        disp = cur["headers"].get(b"content-disposition", b"")
        _v, params = parse_options_header(disp)
        name = params.get(b"name", b"").decode("utf-8", "replace")
        sink["name"] = name
        if name not in KNOWN_FIELDS:
            sink["kind"] = "ignore"  # read and dropped: never stored
        elif name == "file":
            if form.has_file:
                raise _bad("send one ZIP in the form")
            form.has_file = True
            form.filename = (params.get(b"filename") or b"").decode("utf-8", "replace")[:200]
            sink["fh"] = zip_path.open("wb")
            sink["kind"] = "file"
        elif name == "labels":
            sink["buf"] = bytearray()
            sink["kind"] = "labels"
        else:
            sink["buf"] = bytearray()
            sink["kind"] = "field"

    def on_part_data(data: bytes, start: int, end: int) -> None:
        chunk = data[start:end]
        kind = sink["kind"]
        if kind == "file":
            form.file_size += len(chunk)
            if form.file_size > max_file_bytes:
                raise _too_big(max_file_bytes)
            pending.append(chunk)
        elif kind == "labels":
            sink["buf"].extend(chunk)
            if len(sink["buf"]) > MAX_LABELS_BYTES:
                raise ApiError(
                    status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                    "images_csv_invalid",
                    "the labels CSV is larger than 5 MB",
                )
        elif kind == "field":
            sink["buf"].extend(chunk)
            if len(sink["buf"]) > MAX_FIELD_BYTES:
                raise _bad("a text field is too long")

    def on_part_end() -> None:
        kind = sink["kind"]
        if kind == "file":
            to_close.append(sink["fh"])  # closed after the pending bytes are written
            sink["fh"] = None
        elif kind == "labels":
            form.labels = bytes(sink["buf"])
        elif kind == "field":
            form.fields[sink["name"]] = bytes(sink["buf"]).decode("utf-8", "replace")

    parser = multipart.MultipartParser(
        boundary,
        {
            "on_part_begin": on_part_begin,
            "on_header_field": on_header_field,
            "on_header_value": on_header_value,
            "on_header_end": on_header_end,
            "on_headers_finished": on_headers_finished,
            "on_part_data": on_part_data,
            "on_part_end": on_part_end,
        },
    )

    def write_pending(handle: Any, blob: bytes) -> None:
        handle.write(blob)

    total = declared / s.images_upload_min_bytes_per_s + 30
    received = 0
    floor = RateFloor(s.images_upload_min_bytes_per_s / 4, anyio.current_time())
    try:
        async for chunk in timed_stream(request, idle=s.images_upload_idle_seconds, total=total):
            received += len(chunk)
            floor.check(received, anyio.current_time())
            if received > declared + 1024:  # the server enforces it; belt and braces
                raise _too_big(max_file_bytes)
            parser.write(chunk)
            if pending:
                blob = b"".join(pending)
                pending.clear()
                # The file part is the only one that fills ``pending``; its handle is
                # the open one, or the one that closed in this very chunk.
                handle = sink["fh"] or (to_close[-1] if to_close else None)
                if handle is not None:
                    await anyio.to_thread.run_sync(write_pending, handle, blob)
            while to_close:
                await anyio.to_thread.run_sync(to_close.pop().close)
        parser.finalize()
    except ApiError:
        raise
    except TimeoutError as exc:
        raise _timeout() from exc
    except Exception as exc:  # noqa: BLE001 - a malformed body is the caller's to fix
        raise _bad("the upload could not be read as a form") from exc
    finally:
        for h in [sink["fh"], *to_close]:
            if h is not None:
                h.close()
    if not form.has_file:
        raise _bad("the upload needs a ZIP in a part named file")
    return form
