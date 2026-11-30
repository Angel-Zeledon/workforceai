"""Spreadsheet integrations: =PREDECIR() for Google Sheets and Excel.

The Apps Script file and the Excel custom-functions add-in live under
``assets/`` as plain files (they are tested with Node, see
``apps/web/src/integrations``). This module prefills them for one deployment
and builds the sample sheet users download.
"""

from __future__ import annotations

import csv
import io
import json
import re
import struct
import zlib
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

ASSETS = Path(__file__).parent / "assets"

#: Files the public asset route serves for the Excel add-in (an allowlist).
EXCEL_ASSETS: dict[str, str] = {
    "functions.js": "application/javascript; charset=utf-8",
    "functions.json": "application/json; charset=utf-8",
    "taskpane.html": "text/html; charset=utf-8",
    "taskpane.js": "application/javascript; charset=utf-8",
}
ICON_SIZES = (16, 32, 64, 80)

_DEFAULTS_LINE = re.compile(r"^var MLFLOW_DEFAULTS = .*;$", re.MULTILINE)


def _read(rel: str) -> str:
    return (ASSETS / rel).read_text(encoding="utf-8")


def _defaults_line(base_url: str, slug: str, columns: list[str]) -> str:
    blob = json.dumps({"baseUrl": base_url, "endpoint": slug, "columns": columns}, ensure_ascii=False)
    # Keep the file one safe line: no script can leave the string.
    return "var MLFLOW_DEFAULTS = " + blob.replace("</", "<\\/") + ";"


def sheets_script(base_url: str, slug: str, columns: list[str]) -> str:
    """``Code.gs`` with the deployment's address, slug and column order filled in."""
    src = _read("sheets/Code.gs")
    return _DEFAULTS_LINE.sub(lambda _m: _defaults_line(base_url, slug, columns), src, count=1)


def excel_asset(name: str) -> str | None:
    return _read(f"excel/{name}") if name in EXCEL_ASSETS else None


def excel_manifest(api_base: str) -> str:
    """The add-in manifest for the server at ``api_base`` (its public URL)."""
    parts = urlsplit(api_base)
    site = f"{parts.scheme}://{parts.netloc}"
    base = f"{api_base.rstrip('/')}/api/v1/integrations/excel/assets"
    return _read("excel/manifest.xml").replace("{{BASE}}", base).replace("{{SITE}}", site)


def icon_png(size: int) -> bytes:
    """A flat square PNG (accent blue with a white mark): the add-in icon."""
    blue, white = (37, 99, 235), (255, 255, 255)
    lo, hi = size * 0.28, size * 0.72
    rows = bytearray()
    for y in range(size):
        rows.append(0)
        for x in range(size):
            inside = lo <= x < hi and lo <= y < hi
            rows += bytes(white if inside and (x - lo) % (size * 0.2) < size * 0.1 else blue)

    def chunk(tag: bytes, data: bytes) -> bytes:
        body = tag + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)

    ihdr = struct.pack(">IIBBBBB", size, size, 8, 2, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", zlib.compress(bytes(rows))) + chunk(b"IEND", b"")


def template_csv(columns: list[str], example: dict[str, Any]) -> bytes:
    """Header row + one example row. UTF-8 with BOM so Excel reads accents."""
    buf = io.StringIO(newline="")
    w = csv.writer(buf)
    w.writerow(columns)
    w.writerow(["" if example.get(c) is None else example.get(c) for c in columns])
    return b"\xef\xbb\xbf" + buf.getvalue().encode("utf-8")


def template_xlsx(columns: list[str], example: dict[str, Any], slug: str, lang: str = "es") -> bytes:
    """A workbook with the right headers, one example row and a how-to sheet."""
    from openpyxl import Workbook
    from openpyxl.styles import Font

    es = lang == "es"
    wb = Workbook()
    ws = wb.active
    ws.title = "Datos" if es else "Data"
    ws.append(columns)
    ws.append([example.get(c) for c in columns])
    for cell in ws[1]:
        cell.font = Font(bold=True)
    for i, c in enumerate(columns, start=1):
        ws.column_dimensions[ws.cell(row=1, column=i).column_letter].width = max(12, min(40, len(c) + 4))
    ws.freeze_panes = "A2"
    last = ws.cell(row=1, column=len(columns)).column_letter
    help_ws = wb.create_sheet("Cómo usar" if es else "How to use")
    lines = (
        [
            "Escribe tus filas debajo de la cabecera (el orden de las columnas da igual).",
            f"Google Sheets:  =PREDECIR(\"{slug}\"; A1:{last}100)",
            f"Excel:  =MLFLOW.PREDECIR(\"{slug}\"; A1:{last}100)",
            "Probabilidad:  =PREDECIR_PROB(...)  /  =MLFLOW.PREDECIR_PROB(...)",
            "La clave de API se guarda en el panel de mlflow, nunca en esta hoja.",
        ]
        if es
        else [
            "Type your rows under the header (column order does not matter).",
            f"Google Sheets:  =PREDECIR(\"{slug}\", A1:{last}100)",
            f"Excel:  =MLFLOW.PREDECIR(\"{slug}\", A1:{last}100)",
            "Probability:  =PREDECIR_PROB(...)  /  =MLFLOW.PREDECIR_PROB(...)",
            "The API key is kept in the mlflow panel, never in this sheet.",
        ]
    )
    for line in lines:
        help_ws.append([line])
    help_ws.column_dimensions["A"].width = 90
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()
