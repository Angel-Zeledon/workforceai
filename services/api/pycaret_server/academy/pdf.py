"""Certificate PDF, written by hand (no PDF dependency).

One A4 landscape page with the standard Helvetica fonts (every PDF reader
has them, so nothing is embedded), WinAnsi encoding (Windows-1252: covers
English and Spanish; other characters print as ``?``) and the stacked mymlflow
tile drawn from its vector outlines. The output is small (a few KB) and
deterministic for the same inputs, which keeps it testable.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime

from pycaret_server.academy.brand_paths import PATHS, TILE_FILL, TILE_RADIUS, TILE_SIZE

PAGE_W, PAGE_H = 842.0, 595.0

# Advance widths (1/1000 em) for Windows-1252 bytes 32..255, from the Adobe
# Helvetica / Helvetica-Bold AFM metrics. 0 = unmapped byte (drawn as "?").
_HELVETICA = (
    "278 278 355 556 556 889 667 191 333 333 389 584 278 333 278 278 556 556 556 556 556 "
    "556 556 556 556 556 278 278 584 584 584 556 1015 667 667 722 722 667 611 778 722 278 "
    "500 667 556 833 722 778 667 778 722 667 611 722 667 944 667 667 611 278 278 278 469 "
    "556 333 556 556 500 556 556 278 556 556 222 222 500 222 833 556 556 556 556 333 500 "
    "278 556 500 722 500 500 500 334 260 334 584 0 0 0 0 0 0 1000 556 556 0 1000 667 333 "
    "1000 0 611 0 0 222 222 333 333 350 556 1000 0 1000 500 333 944 0 500 667 0 333 556 "
    "556 0 556 260 556 333 737 370 556 584 0 737 333 400 584 0 0 333 556 537 278 333 0 365 "
    "556 0 834 0 611 667 667 667 667 667 667 1000 722 667 667 667 667 278 278 278 278 722 "
    "722 778 778 778 778 778 584 778 722 722 722 722 667 667 611 556 556 556 556 556 556 "
    "889 500 556 556 556 556 278 278 278 278 556 556 556 556 556 556 556 584 611 556 556 "
    "556 556 500 556 500"
)
_HELVETICA_BOLD = (
    "278 333 474 556 556 889 722 238 333 333 389 584 278 333 278 278 556 556 556 556 556 "
    "556 556 556 556 556 333 333 584 584 584 611 975 722 722 722 722 667 611 778 722 278 "
    "556 722 611 833 722 778 667 778 722 667 611 722 667 944 667 667 611 333 278 333 584 "
    "556 333 556 611 556 611 556 333 611 611 278 278 556 278 889 611 611 611 611 389 556 "
    "333 611 556 778 556 556 500 389 280 389 584 0 0 0 0 0 0 1000 556 556 0 1000 667 333 "
    "1000 0 611 0 0 278 278 500 500 350 556 1000 0 1000 556 333 944 0 500 667 0 333 556 "
    "556 0 556 280 556 333 737 370 556 584 0 737 333 400 584 0 0 333 611 556 278 333 0 365 "
    "556 0 834 0 611 722 722 722 722 722 722 1000 722 667 667 667 667 278 278 278 278 722 "
    "722 778 778 778 778 778 584 778 722 722 722 722 667 667 611 556 556 556 556 556 556 "
    "889 556 556 556 556 556 278 278 278 278 611 611 611 611 611 611 611 584 611 611 611 "
    "611 611 556 611 556"
)
_WIDTHS = {
    "F1": [int(w) for w in _HELVETICA.split()],
    "F2": [int(w) for w in _HELVETICA_BOLD.split()],
}


def _encode(text: str) -> bytes:
    """Windows-1252 bytes; unmappable or control characters become ``?``."""
    clean = "".join(c if c.isprintable() else " " for c in text)
    out = bytearray(clean.encode("cp1252", errors="replace"))
    widths = _WIDTHS["F1"]
    for i, b in enumerate(out):
        if b < 32 or widths[b - 32] == 0:
            out[i] = ord("?")
    return bytes(out)


def text_width(text: str, font: str, size: float) -> float:
    """Width of ``text`` in points for font ``F1`` (regular) or ``F2`` (bold)."""
    table = _WIDTHS[font]
    return sum(table[b - 32] for b in _encode(text)) * size / 1000.0


def _pdf_string(data: bytes) -> str:
    """A PDF literal string; bytes >= 128 as octal escapes so the file stays ASCII."""
    out = []
    for b in data:
        ch = chr(b)
        if ch in "()\\":
            out.append("\\" + ch)
        elif 32 <= b < 127:
            out.append(ch)
        else:
            out.append(f"\\{b:03o}")
    return "(" + "".join(out) + ")"


def _rgb(hex_color: str) -> tuple[float, float, float]:
    h = hex_color.lstrip("#")
    return tuple(int(h[i : i + 2], 16) / 255.0 for i in (0, 2, 4))  # type: ignore[return-value]


def _f(v: float) -> str:
    s = f"{v:.2f}".rstrip("0").rstrip(".")
    return s if s not in ("", "-0") else "0"


class _Canvas:
    """Collects content-stream operators."""

    def __init__(self) -> None:
        self.ops: list[str] = []

    def fill_color(self, hex_color: str) -> None:
        r, g, b = _rgb(hex_color)
        self.ops.append(f"{_f(r)} {_f(g)} {_f(b)} rg")

    def stroke_color(self, hex_color: str) -> None:
        r, g, b = _rgb(hex_color)
        self.ops.append(f"{_f(r)} {_f(g)} {_f(b)} RG")

    def rect(self, x: float, y: float, w: float, h: float, *, fill: bool = True) -> None:
        self.ops.append(f"{_f(x)} {_f(y)} {_f(w)} {_f(h)} re {'f' if fill else 'S'}")

    def line(self, x1: float, y1: float, x2: float, y2: float, width: float) -> None:
        self.ops.append(f"{_f(width)} w {_f(x1)} {_f(y1)} m {_f(x2)} {_f(y2)} l S")

    def text(self, x: float, y: float, s: str, font: str, size: float, color: str) -> None:
        self.fill_color(color)
        self.ops.append(
            f"BT /{font} {_f(size)} Tf {_f(x)} {_f(y)} Td {_pdf_string(_encode(s))} Tj ET"
        )

    def centered(
        self, y: float, s: str, font: str, size: float, color: str, *, max_width: float = 700
    ) -> float:
        """Draw ``s`` centred, shrinking the size until it fits; return the size used."""
        while size > 8 and text_width(s, font, size) > max_width:
            size -= 1
        self.text((PAGE_W - text_width(s, font, size)) / 2, y, s, font, size, color)
        return size

    def gradient_bar(self, x: float, y: float, w: float, h: float, a: str, b: str) -> None:
        """Horizontal gradient as thin solid strips (works in every reader)."""
        ra, ga, ba = _rgb(a)
        rb, gb, bb = _rgb(b)
        strips = 96
        sw = w / strips
        for i in range(strips):
            t = i / (strips - 1)
            r, g, bl = ra + (rb - ra) * t, ga + (gb - ga) * t, ba + (bb - ba) * t
            self.ops.append(f"{_f(r)} {_f(g)} {_f(bl)} rg")
            self.ops.append(f"{_f(x + i * sw)} {_f(y)} {_f(sw + 0.3)} {_f(h)} re f")

    def tile(self, x: float, y: float, size: float) -> None:
        """The stacked mymlflow tile with its lower-left corner at ``(x, y)``."""
        s = size / TILE_SIZE
        # Flip the SVG's y-down space into PDF's y-up space.
        self.ops.append(f"q {_f(s)} 0 0 {_f(-s)} {_f(x)} {_f(y + size)} cm")
        self.fill_color(TILE_FILL)
        self.ops.append(_rounded_rect(0, 0, TILE_SIZE, TILE_SIZE, TILE_RADIUS) + " f")
        for fill, d in PATHS:
            self.fill_color(fill)
            self.ops.append(svg_path_to_pdf(d) + " f")
        self.ops.append("Q")


def _rounded_rect(x: float, y: float, w: float, h: float, r: float) -> str:
    k = 0.5523 * r  # cubic approximation of a quarter circle
    return " ".join(
        [
            f"{_f(x + r)} {_f(y)} m",
            f"{_f(x + w - r)} {_f(y)} l",
            f"{_f(x + w - r + k)} {_f(y)} {_f(x + w)} {_f(y + r - k)} {_f(x + w)} {_f(y + r)} c",
            f"{_f(x + w)} {_f(y + h - r)} l",
            f"{_f(x + w)} {_f(y + h - r + k)} {_f(x + w - r + k)} {_f(y + h)} {_f(x + w - r)} {_f(y + h)} c",
            f"{_f(x + r)} {_f(y + h)} l",
            f"{_f(x + r - k)} {_f(y + h)} {_f(x)} {_f(y + h - r + k)} {_f(x)} {_f(y + h - r)} c",
            f"{_f(x)} {_f(y + r)} l",
            f"{_f(x)} {_f(y + r - k)} {_f(x + r - k)} {_f(y)} {_f(x + r)} {_f(y)} c h",
        ]
    )


_TOKEN = re.compile(r"[MLHVQZmlhvqz]|-?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?")


def svg_path_to_pdf(d: str) -> str:
    """Translate an absolute SVG path (M L H V Q Z) into PDF path operators.

    Quadratic curves become cubic ones (PDF has no quadratic operator).
    Repeated coordinates after a command reuse that command, as in SVG.
    """
    tokens = _TOKEN.findall(d)
    ops: list[str] = []
    cx = cy = sx = sy = 0.0
    cmd = ""
    i = 0

    def num() -> float:
        nonlocal i
        v = float(tokens[i])
        i += 1
        return v

    while i < len(tokens):
        tok = tokens[i]
        if tok.isalpha():
            cmd = tok
            i += 1
            if cmd in "Zz":
                ops.append("h")
                cx, cy = sx, sy
                continue
        if cmd == "M":
            cx, cy = num(), num()
            sx, sy = cx, cy
            ops.append(f"{_f(cx)} {_f(cy)} m")
            cmd = "L"  # extra pairs after M are line-tos
        elif cmd == "L":
            cx, cy = num(), num()
            ops.append(f"{_f(cx)} {_f(cy)} l")
        elif cmd == "H":
            cx = num()
            ops.append(f"{_f(cx)} {_f(cy)} l")
        elif cmd == "V":
            cy = num()
            ops.append(f"{_f(cx)} {_f(cy)} l")
        elif cmd == "Q":
            qx, qy, x, y = num(), num(), num(), num()
            c1x, c1y = cx + 2 / 3 * (qx - cx), cy + 2 / 3 * (qy - cy)
            c2x, c2y = x + 2 / 3 * (qx - x), y + 2 / 3 * (qy - y)
            ops.append(f"{_f(c1x)} {_f(c1y)} {_f(c2x)} {_f(c2y)} {_f(x)} {_f(y)} c")
            cx, cy = x, y
        else:
            raise ValueError(f"unsupported SVG path command {cmd!r}")
    return " ".join(ops)


@dataclass(frozen=True)
class CertificateText:
    """Everything printed on a certificate, already localised."""

    heading: str
    certifies: str
    name: str
    completed: str
    course: str
    score_line: str
    date_label: str
    date: str
    code_label: str
    code: str
    verify_line: str
    footer: str
    note: str
    verify_url: str
    email: str = ""


_MONTHS_ES = (
    "enero febrero marzo abril mayo junio julio agosto septiembre octubre noviembre diciembre"
).split()
_MONTHS_EN = (
    "January February March April May June July August September October November December"
).split()


def certificate_text(
    *,
    locale: str,
    name: str,
    course_title: str,
    score: float,
    issued_at: datetime,
    code: str,
    verify_url: str,
    email: str = "",
) -> CertificateText:
    """Localised wording for the certificate (``en`` or ``es``)."""
    pct = round(score * 100)
    if locale == "es":
        date = f"{issued_at.day} de {_MONTHS_ES[issued_at.month - 1]} de {issued_at.year}"
        return CertificateText(
            heading="Certificado de usuario de Mymlflow",
            certifies="Se certifica que",
            name=name,
            completed="aprobó el examen de certificación de usuario de Mymlflow",
            course=course_title,
            score_line=f"Resultado: {pct} %",
            date_label="Fecha de emisión",
            date=date,
            code_label="Código del certificado",
            code=code,
            verify_line=f"Verifícalo en {verify_url}",
            footer="Mymlflow Learning",
            note="Examen en línea, no supervisado.",
            verify_url=verify_url,
            email=email,
        )
    date = f"{_MONTHS_EN[issued_at.month - 1]} {issued_at.day}, {issued_at.year}"
    return CertificateText(
        heading="Mymlflow user certificate",
        certifies="This certifies that",
        name=name,
        completed="passed the Mymlflow user certification exam",
        course=course_title,
        score_line=f"Score: {pct}%",
        date_label="Date of issue",
        date=date,
        code_label="Certificate ID",
        code=code,
        verify_line=f"Verify it at {verify_url}",
        footer="Mymlflow Learning",
        note="Online, unproctored exam.",
        verify_url=verify_url,
        email=email,
    )


def _content(t: CertificateText) -> bytes:
    c = _Canvas()
    ink9, ink6, ink4 = "#09090b", "#52525b", "#a1a1aa"
    c.fill_color("#ffffff")
    c.rect(0, 0, PAGE_W, PAGE_H)
    c.stroke_color("#ececef")
    c.ops.append("1 w")
    c.rect(24, 24, PAGE_W - 48, PAGE_H - 48, fill=False)
    c.gradient_bar(24, PAGE_H - 32, PAGE_W - 48, 8, "#2563eb", "#06b6d4")
    c.tile((PAGE_W - 60) / 2, 465, 60)
    c.centered(440, t.footer.upper(), "F2", 9, ink4)
    c.centered(392, t.heading, "F2", 30, ink9)
    c.centered(356, t.certifies, "F1", 14, ink6)
    c.centered(314, t.name, "F2", 34, ink9, max_width=680)
    if t.email:
        c.centered(292, t.email, "F1", 11, ink6, max_width=680)
    c.stroke_color("#d4d4d8")
    c.line(PAGE_W / 2 - 180, 280, PAGE_W / 2 + 180, 280, 0.8)
    c.centered(258, t.completed, "F1", 14, ink6)
    c.centered(228, t.course, "F2", 20, "#1d4ed8", max_width=720)
    c.centered(202, t.score_line, "F1", 12, ink6)
    for cx, label, value in ((220, t.date_label, t.date), (622, t.code_label, t.code)):
        c.text(cx - text_width(label, "F1", 10) / 2, 128, label, "F1", 10, ink4)
        c.text(cx - text_width(value, "F2", 14) / 2, 108, value, "F2", 14, ink9)
        c.stroke_color("#e4e4e7")
        c.line(cx - 110, 100, cx + 110, 100, 0.6)
    c.centered(62, t.verify_line, "F1", 9.5, ink6, max_width=760)
    c.centered(46, t.note, "F1", 9, ink4, max_width=760)
    return ("\n".join(c.ops) + "\n").encode("ascii")


def render_certificate_pdf(t: CertificateText) -> bytes:
    """Return the bytes of a one-page PDF for ``t``."""
    content = _content(t)
    info_title = _pdf_string(_encode(f"{t.heading}: {t.course}"))
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        (
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {_f(PAGE_W)} {_f(PAGE_H)}] "
            "/Resources << /Font << /F1 4 0 R /F2 5 0 R >> >> /Contents 6 0 R "
            # The verification line is a link.
            "/Annots [<< /Type /Annot /Subtype /Link /Border [0 0 0] /Rect [60 54 782 76] "
            f"/A << /S /URI /URI {_pdf_string(t.verify_url.encode('ascii', 'replace'))} >> >>] >>"
        ).encode(),
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>",
        f"<< /Length {len(content)} >>\nstream\n".encode() + content + b"endstream",
        f"<< /Title {info_title} /Producer (mymlflow) >>".encode(),
    ]
    out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = []
    for n, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += f"{n} 0 obj\n".encode() + body + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    for off in offsets:
        out += f"{off:010d} 00000 n \n".encode()
    out += (
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R /Info {len(objects)} 0 R >>\n"
        f"startxref\n{xref}\n%%EOF\n"
    ).encode()
    return bytes(out)
