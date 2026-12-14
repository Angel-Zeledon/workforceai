"""Shared input handling of the labio tools: bounded base64 files and text decoding."""

from __future__ import annotations

import base64
import binascii
from typing import Any

from pycaret_server.science.errors import ToolError, bad_input
from pycaret_server.science.result import L

MAX_FILE_BYTES = 8 * 1024 * 1024
TABLE_ROWS = 5000


def read_file(p: dict[str, Any], name: str = "file", max_bytes: int = MAX_FILE_BYTES) -> tuple[str, bytes]:
    """``{"filename", "content_b64"}`` -> ``(filename, bytes)``. The size is checked before decoding."""
    v = p.get(name)
    if not isinstance(v, dict) or not isinstance(v.get("content_b64"), str) or not v["content_b64"]:
        raise bad_input("Choose a file to read.", "Elige un archivo para leer.", name=name)
    b64 = v["content_b64"]
    if b64.startswith("data:") and "," in b64[:200]:
        b64 = b64.split(",", 1)[1]
    est = len(b64) * 3 // 4 - (2 if b64.endswith("==") else 1 if b64.endswith("=") else 0)
    if est > max_bytes:
        raise ToolError("science_too_large", f"The file is larger than {max_bytes // (1024 * 1024)} MB.",
                        f"El archivo supera los {max_bytes // (1024 * 1024)} MB.", max_mb=max_bytes // (1024 * 1024))
    try:
        raw = base64.b64decode("".join(b64.split()), validate=True)
    except (binascii.Error, ValueError):
        raise bad_input("The file content is not valid base64.", "El contenido del archivo no es base64 válido.") from None
    if len(raw) > max_bytes:
        raise ToolError("science_too_large", f"The file is larger than {max_bytes // (1024 * 1024)} MB.",
                        f"El archivo supera los {max_bytes // (1024 * 1024)} MB.", max_mb=max_bytes // (1024 * 1024))
    if not raw:
        raise bad_input("The file is empty.", "El archivo está vacío.")
    return str(v.get("filename") or "file")[:200], raw


def decode_text(raw: bytes) -> tuple[str, str]:
    """Decode instrument text: BOMs first, then UTF-8, then Latin-1. Returns ``(text, encoding)``."""
    if raw.startswith(b"\xef\xbb\xbf"):
        return raw[3:].decode("utf-8", errors="replace"), "utf-8-sig"
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        return raw.decode("utf-16", errors="replace"), "utf-16"
    try:
        return raw.decode("utf-8"), "utf-8"
    except UnicodeDecodeError:
        return raw.decode("latin-1"), "latin-1"


def thin_rows(rows: list[Any], limit: int = TABLE_ROWS) -> tuple[list[Any], Any]:
    n = len(rows)
    if n <= limit:
        return rows, None
    step = (n - 1) / (limit - 1)
    keep = sorted({int(round(i * step)) for i in range(limit)})
    return [rows[i] for i in keep], L(f"Evenly thinned from {n} to {len(keep)} rows for display.",
                                       f"Reducida de {n} a {len(keep)} filas para mostrarla, con paso uniforme.")
