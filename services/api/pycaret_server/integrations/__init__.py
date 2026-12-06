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


_DEFAULT_BASE_LINE = re.compile(r"^var MLFLOW_DEFAULT_BASE = .*;$", re.MULTILINE)

#: Content-Security-Policy per served add-in file. The task pane may load
#: office.js from Microsoft's CDN and nothing else; it is framed by Office.
_OFFICE_FRAMES = (
    "https://*.office.com https://*.office365.com https://*.officeapps.live.com "
    "https://*.microsoft.com https://*.sharepoint.com https://*.outlook.com"
)
CSP_TASKPANE = (
    "default-src 'none'; script-src 'self' https://appsforoffice.microsoft.com; "
    "style-src 'self' 'unsafe-inline'; img-src 'self' data:; connect-src 'self'; "
    f"base-uri 'none'; form-action 'none'; frame-ancestors {_OFFICE_FRAMES}"
)
CSP_STATIC = "default-src 'none'; sandbox; frame-ancestors 'none'"


def excel_asset(name: str, base_url: str | None = None) -> str | None:
    """A file of the add-in; with ``base_url`` the instance address is filled in."""
    if name not in EXCEL_ASSETS:
        return None
    text = _read(f"excel/{name}")
    if base_url is None:
        return text
    if name == "functions.js":
        return _DEFAULTS_LINE.sub(lambda _m: _defaults_line(base_url, "", []), text, count=1)
    if name == "taskpane.js":
        blob = json.dumps(base_url).replace("</", "<\\/")
        return _DEFAULT_BASE_LINE.sub(lambda _m: f"var MLFLOW_DEFAULT_BASE = {blob};", text, count=1)
    return text


def asset_headers(name: str) -> dict[str, str]:
    """Security headers for an add-in file (the app's own CSP does not cover /api/)."""
    csp = CSP_TASKPANE if name == "taskpane.html" else CSP_STATIC
    return {
        "Content-Security-Policy": csp,
        "X-Content-Type-Options": "nosniff",
        "Referrer-Policy": "no-referrer",
        "Cache-Control": "no-cache",
    }


_FORMULA_START = ("=", "+", "-", "@", "\t", "\r")


def safe_cell(value: Any) -> Any:
    """A spreadsheet-safe copy of ``value``.

    Text that starts with ``= + - @`` (or a tab / carriage return) is run as a
    formula by Excel and Sheets when the file is opened, and headers and
    sample values come from a dataset someone else may have written. Such text
    gets a leading apostrophe; numbers and booleans are left alone.
    """
    if isinstance(value, str) and value.startswith(_FORMULA_START):
        return "'" + value
    return value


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
    w.writerow([safe_cell(c) for c in columns])
    w.writerow(["" if example.get(c) is None else safe_cell(example.get(c)) for c in columns])
    return b"\xef\xbb\xbf" + buf.getvalue().encode("utf-8")


def template_xlsx(columns: list[str], example: dict[str, Any], slug: str, lang: str = "es") -> bytes:
    """A workbook with the right headers, one example row and a how-to sheet."""
    from openpyxl import Workbook
    from openpyxl.styles import Font

    es = lang == "es"
    wb = Workbook()
    ws = wb.active
    ws.title = "Datos" if es else "Data"
    # Text cells are stored as strings (never as formulas) and quote-prefixed.
    for row in ([c for c in columns], [example.get(c) for c in columns]):
        ws.append(row)
    for r in ws.iter_rows():
        for cell in r:
            if isinstance(cell.value, str):
                cell.data_type = "s"  # text, never a formula
                cell.quotePrefix = cell.value.startswith(_FORMULA_START)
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
            "La clave de API se guarda en el panel de mymlflow, nunca en esta hoja.",
        ]
        if es
        else [
            "Type your rows under the header (column order does not matter).",
            f"Google Sheets:  =PREDECIR(\"{slug}\", A1:{last}100)",
            f"Excel:  =MLFLOW.PREDECIR(\"{slug}\", A1:{last}100)",
            "Probability:  =PREDECIR_PROB(...)  /  =MLFLOW.PREDECIR_PROB(...)",
            "The API key is kept in the mymlflow panel, never in this sheet.",
        ]
    )
    for line in lines:
        help_ws.append([line])
        help_ws.cell(row=help_ws.max_row, column=1).data_type = "s"
    help_ws.column_dimensions["A"].width = 90
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()
