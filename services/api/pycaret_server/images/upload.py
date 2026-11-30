"""Read the multipart body of an image upload ourselves, after authentication.

FastAPI parses a declared ``File()`` parameter before it resolves the
dependencies that authenticate the caller, so a route that declares one would
spool a stranger's body to disk first. The upload route therefore declares no
body at all and calls :func:`read_upload` once the caller is known and the
size is checked: the ZIP part is streamed straight into the staging file with a
byte cap enforced while it arrives, the labels CSV and the text fields are
kept in memory with small caps, and anything else is thrown away.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from fastapi import Request, status

from pycaret_server.errors import ApiError

try:  # same import dance as Starlette's own form parser
    import python_multipart as multipart
    from python_multipart.multipart import parse_options_header
except ImportError:  # pragma: no cover - older python-multipart
    import multipart  # type: ignore[no-redef]
    from multipart.multipart import parse_options_header  # type: ignore[no-redef]

MAX_LABELS_BYTES = 5 * 1024 * 1024
MAX_FIELD_BYTES = 64 * 1024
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


async def read_upload(request: Request, zip_path: Path, *, max_file_bytes: int) -> UploadForm:
    """Stream the multipart body: ``file`` to ``zip_path``, ``labels`` and fields in memory."""
    declared = check_declared_size(request, max_file_bytes)
    ctype = request.headers.get("content-type", "")
    main, opts = parse_options_header(ctype)
    boundary = opts.get(b"boundary")
    if main.lower() != b"multipart/form-data" or not boundary:
        raise _bad("send multipart/form-data with a file part and a name")

    form = UploadForm()
    cur: dict[str, Any] = {}
    sink: dict[str, Any] = {"fh": None, "buf": None, "kind": None}

    def on_part_begin() -> None:
        cur.clear()
        cur.update(headers={}, hf=b"", hv=b"")
        sink.update(fh=None, buf=None, kind=None)

    def on_header_field(data: bytes, start: int, end: int) -> None:
        cur["hf"] += data[start:end]

    def on_header_value(data: bytes, start: int, end: int) -> None:
        cur["hv"] += data[start:end]

    def on_header_end() -> None:
        cur["headers"][cur["hf"].lower()] = cur["hv"]
        cur["hf"], cur["hv"] = b"", b""

    def on_headers_finished() -> None:
        disp = cur["headers"].get(b"content-disposition", b"")
        _v, params = parse_options_header(disp)
        name = params.get(b"name", b"").decode("utf-8", "replace")
        sink["name"] = name
        if name == "file":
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
            sink["fh"].write(chunk)
        elif kind == "labels":
            sink["buf"].extend(chunk)
            if len(sink["buf"]) > MAX_LABELS_BYTES:
                raise ApiError(
                    status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                    "images_csv_invalid",
                    "the labels CSV is larger than 5 MB",
                )
        else:
            sink["buf"].extend(chunk)
            if len(sink["buf"]) > MAX_FIELD_BYTES:
                raise _bad("a text field is too long")

    def on_part_end() -> None:
        kind = sink["kind"]
        if kind == "file":
            sink["fh"].close()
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
    received = 0
    try:
        async for chunk in request.stream():
            received += len(chunk)
            if received > declared + 1024:  # the server enforces it; belt and braces
                raise _too_big(max_file_bytes)
            parser.write(chunk)
        parser.finalize()
    except ApiError:
        raise
    except Exception as exc:  # noqa: BLE001 - a malformed body is the caller's to fix
        raise _bad("the upload could not be read as a form") from exc
    finally:
        if sink["fh"] is not None:
            sink["fh"].close()
    if not form.has_file:
        raise _bad("the upload needs a ZIP in a part named file")
    return form
