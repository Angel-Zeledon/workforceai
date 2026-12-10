"""AutoDoc writers: HTML, PDF and DOCX from the sections of ``autodoc.content.build``.

HTML is one self-contained page (inline CSS, the logo as a data URL). PDF reuses
the report's ``pdfdoc.Document``. DOCX is plain WordprocessingML written with
the standard library (``zipfile``); it carries the text, tables and header, not
the logo or the bar charts (bars become "label: value" lines).
"""

from __future__ import annotations

import base64
import io
import zipfile
from html import escape
from typing import Any

from pycaret_server.model_report.pdfdoc import Document, _Logo

MAX_PDF_PAGES = 40


def _logo_png(template: dict[str, Any]) -> bytes | None:
    raw = template.get("logo_png_b64")
    return base64.b64decode(raw) if raw else None


# ------------------------------------------------------------------- HTML

_CSS = (
    "body{font:14px/1.5 -apple-system,Segoe UI,Helvetica,Arial,sans-serif;color:#18181b;"
    "max-width:820px;margin:32px auto;padding:0 20px}h1{font-size:24px;margin:.2em 0}"
    "h2{font-size:17px;margin-top:1.8em;border-bottom:1px solid #e4e4e7;padding-bottom:4px;"
    "color:#1d4ed8}.sub,.note,.hdr,footer{color:#52525b;font-size:12.5px}table{border-collapse:collapse;"
    "width:100%;margin:.6em 0}th,td{text-align:left;padding:4px 10px 4px 0;border-bottom:1px solid #f4f4f5;"
    "vertical-align:top}th{color:#52525b;font-weight:500}.bar{display:flex;align-items:center;gap:8px;"
    "margin:3px 0}.bar .l{width:190px}.bar .t{flex:1;background:#f4f4f5;height:10px}.bar .f{background:#2563eb;"
    "height:10px}.bar .v{width:70px;font-weight:600}img.logo{max-height:48px;max-width:180px}"
    "@media print{body{margin:0}}"
)


def _html_block(b: tuple[Any, ...]) -> str:
    kind = b[0]
    if kind == "p":
        return f"<p>{escape(str(b[1]))}</p>"
    if kind == "note":
        return f'<p class="note">{escape(str(b[1]))}</p>'
    if kind == "bullets":
        return "<ul>" + "".join(f"<li>{escape(str(i))}</li>" for i in b[1]) + "</ul>"
    if kind == "kv":
        rows = "".join(f"<tr><th>{escape(str(k))}</th><td>{escape(str(v))}</td></tr>" for k, v in b[1])
        return f"<table>{rows}</table>"
    if kind == "bars":
        return "".join(
            f'<div class="bar"><span class="l">{escape(str(lab))}</span><span class="t">'
            f'<div class="f" style="width:{max(0.0, min(1.0, frac)) * 100:.1f}%"></div>'
            f'</span><span class="v">{escape(str(val))}</span></div>'
            for lab, frac, val in b[1]
        )
    if kind == "table":
        head = "".join(f"<th>{escape(str(h))}</th>" for h in b[1])
        body = "".join(
            "<tr>" + "".join(f"<td>{escape(str(c))}</td>" for c in row) + "</tr>" for row in b[2]
        )
        return f"<table><tr>{head}</tr>{body}</table>"
    return ""


def to_html(doc: dict[str, Any], template: dict[str, Any]) -> str:
    logo = _logo_png(template)
    img = (
        f'<img class="logo" alt="" src="data:image/png;base64,{base64.b64encode(logo).decode()}">'
        if logo
        else ""
    )
    parts = [
        f'<!doctype html><html lang="{escape(doc["lang"])}"><head><meta charset="utf-8">',
        f"<title>{escape(doc['title'])}</title><style>{_CSS}</style></head><body>",
        img,
        f'<div class="hdr">{escape(doc["header"])}</div>' if doc["header"] else "",
        f"<h1>{escape(doc['title'])}</h1><p class=\"sub\">{escape(doc['subtitle'])}</p>",
    ]
    for sec in doc["sections"]:
        parts.append(f"<section id=\"{escape(sec['id'])}\"><h2>{escape(sec['title'])}</h2>")
        parts.extend(_html_block(b) for b in sec["blocks"])
        parts.append("</section>")
    parts.append(f"<footer>{escape(doc['footer'])}</footer></body></html>")
    return "".join(parts)


# -------------------------------------------------------------------- PDF


def to_pdf(doc: dict[str, Any], template: dict[str, Any]) -> bytes:
    png = _logo_png(template)
    out = Document(
        title=doc["title"],
        brand=doc["brand"],
        footer_note=doc["footer"],
        page_label=doc["page"],
        logo=_Logo.from_png(png) if png else None,
        white_label=bool(png),
        max_pages=MAX_PDF_PAGES,
    )
    out.title_block(doc["title"], doc["header"] or doc["subtitle"])
    for sec in doc["sections"]:
        out.heading(sec["title"])
        for b in sec["blocks"]:
            kind = b[0]
            if kind == "p":
                out.paragraph(str(b[1]))
            elif kind == "note":
                out.note(str(b[1]))
            elif kind == "bullets":
                out.bullets([str(i) for i in b[1]])
            elif kind == "kv":
                out.key_values([(str(k), str(v)) for k, v in b[1]])
            elif kind == "bars":
                out.bars([(str(a), float(f), str(v)) for a, f, v in b[1]])
            elif kind == "table":
                out.key_values(
                    [(str(r[0]), "   ".join(str(c) for c in r[1:])) for r in b[2]], size=9.5
                )
    return out.render()


# ------------------------------------------------------------------- DOCX

_CT = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
    '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
    '<Default Extension="xml" ContentType="application/xml"/>'
    '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
    "</Types>"
)
_RELS = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
    '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>'
    "</Relationships>"
)
_NS = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'


def _xml(text: Any) -> str:
    clean = "".join(c for c in str(text) if c in "\t\n\r" or ord(c) >= 32)
    return escape(clean, quote=False)


def _para(text: Any, *, bold: bool = False, size: int | None = None, bullet: bool = False) -> str:
    rpr = ("<w:b/>" if bold else "") + (f'<w:sz w:val="{size}"/>' if size else "")
    ppr = '<w:pPr><w:ind w:left="360" w:hanging="220"/></w:pPr>' if bullet else ""
    prefix = "• " if bullet else ""
    return (
        f'<w:p>{ppr}<w:r><w:rPr>{rpr}</w:rPr><w:t xml:space="preserve">{_xml(prefix + str(text))}'
        "</w:t></w:r></w:p>"
    )


def _table(rows: list[list[Any]], head: list[Any] | None = None) -> str:
    def row(cells: list[Any], bold: bool) -> str:
        return "<w:tr>" + "".join(
            f'<w:tc><w:tcPr><w:tcW w:w="0" w:type="auto"/></w:tcPr>{_para(c, bold=bold)}</w:tc>'
            for c in cells
        ) + "</w:tr>"

    borders = "".join(
        f'<w:{e} w:val="single" w:sz="4" w:color="D4D4D8"/>'
        for e in ("top", "left", "bottom", "right", "insideH", "insideV")
    )
    return (
        f"<w:tbl><w:tblPr><w:tblW w:w=\"5000\" w:type=\"pct\"/><w:tblBorders>{borders}</w:tblBorders></w:tblPr>"
        + (row(head, True) if head else "")
        + "".join(row(r, False) for r in rows)
        + "</w:tbl>"
        + _para("")
    )


def to_docx(doc: dict[str, Any], template: dict[str, Any]) -> bytes:  # noqa: ARG001
    body: list[str] = []
    if doc["header"]:
        body.append(_para(doc["header"], size=20))
    body += [_para(doc["title"], bold=True, size=44), _para(doc["subtitle"], size=20)]
    for sec in doc["sections"]:
        body.append(_para(sec["title"], bold=True, size=30))
        for b in sec["blocks"]:
            kind = b[0]
            if kind in ("p", "note"):
                body.append(_para(b[1], size=18 if kind == "note" else None))
            elif kind == "bullets":
                body.extend(_para(i, bullet=True) for i in b[1])
            elif kind == "kv":
                body.append(_table([[k, v] for k, v in b[1]]))
            elif kind == "bars":
                body.append(_table([[a, v] for a, _f, v in b[1]]))
            elif kind == "table":
                body.append(_table([list(r) for r in b[2]], list(b[1])))
    body.append(_para(doc["footer"], size=18))
    xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f"<w:document {_NS}><w:body>{''.join(body)}"
        '<w:sectPr><w:pgSz w:w="11906" w:h="16838"/><w:pgMar w:top="1134" w:right="1134" '
        'w:bottom="1134" w:left="1134" w:header="708" w:footer="708" w:gutter="0"/></w:sectPr>'
        "</w:body></w:document>"
    )
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", _CT)
        z.writestr("_rels/.rels", _RELS)
        z.writestr("word/document.xml", xml)
    return buf.getvalue()
