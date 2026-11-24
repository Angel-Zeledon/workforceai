"""Small multi-page A4 PDF writer on top of the certificate PDF primitives.

Same hand-written PDF (Helvetica, WinAnsi, no dependency) as
``pycaret_server.academy.pdf``; this module only adds flowing text, bullets,
key/value rows, horizontal bar charts, page footers and page breaks.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from pycaret_server.academy.pdf import _Canvas, _encode, _f, _pdf_string, text_width

PAGE_W, PAGE_H = 595.0, 842.0
MARGIN = 54.0
CONTENT_W = PAGE_W - 2 * MARGIN
MAX_PAGES = 6

INK9, INK6, INK4, ACCENT, RULE = "#09090b", "#52525b", "#a1a1aa", "#1d4ed8", "#e4e4e7"


@dataclass
class _Page:
    canvas: _Canvas = field(default_factory=_Canvas)


def wrap(text: str, font: str, size: float, width: float) -> list[str]:
    """Greedy word wrap; a word wider than ``width`` is split by characters."""
    lines: list[str] = []
    for para in str(text).split("\n"):
        cur = ""
        for word in para.split(" "):
            cand = f"{cur} {word}" if cur else word
            if text_width(cand, font, size) <= width:
                cur = cand
                continue
            if cur:
                lines.append(cur)
                cur = ""
            while text_width(word, font, size) > width and len(word) > 1:
                k = len(word)
                while k > 1 and text_width(word[:k], font, size) > width:
                    k -= 1
                lines.append(word[:k])
                word = word[k:]
            cur = word
        lines.append(cur)
    return lines


class Document:
    """Collects blocks top to bottom and starts a new page when one is full."""

    def __init__(self, *, title: str, brand: str, footer_note: str, page_label: str) -> None:
        self.title = title
        self.brand = brand
        self.footer_note = footer_note
        self.page_label = page_label
        self.pages: list[_Page] = []
        self.y = 0.0
        self.truncated = False
        self._new_page()

    # ---------------------------------------------------------------- paging
    def _new_page(self) -> bool:
        if len(self.pages) >= MAX_PAGES:
            self.truncated = True
            return False
        self.pages.append(_Page())
        self.y = PAGE_H - MARGIN
        return True

    @property
    def _c(self) -> _Canvas:
        return self.pages[-1].canvas

    def _room(self, height: float) -> bool:
        """Make ``height`` points available (new page if needed); False when capped."""
        if self.truncated:
            return False
        if self.y - height < MARGIN + 28:
            return self._new_page()
        return True

    # ---------------------------------------------------------------- blocks
    def title_block(self, title: str, subtitle: str) -> None:
        c = self._c
        c.gradient_bar(0, PAGE_H - 10, PAGE_W, 10, "#2563eb", "#06b6d4")
        c.tile(MARGIN, PAGE_H - MARGIN - 34, 34)
        c.text(MARGIN + 46, PAGE_H - MARGIN - 8, self.brand.upper(), "F2", 9, INK4)
        self.y = PAGE_H - MARGIN - 52
        for line in wrap(title, "F2", 22, CONTENT_W):
            c.text(MARGIN, self.y - 16, line, "F2", 22, INK9)
            self.y -= 27
        for line in wrap(subtitle, "F1", 10.5, CONTENT_W):
            c.text(MARGIN, self.y - 8, line, "F1", 10.5, INK6)
            self.y -= 14
        self.y -= 8

    def heading(self, text: str) -> None:
        if not self._room(60):
            return
        self.y -= 10
        self._c.text(MARGIN, self.y - 12, text, "F2", 13.5, ACCENT)
        self._c.stroke_color(RULE)
        self._c.line(MARGIN, self.y - 18, PAGE_W - MARGIN, self.y - 18, 0.8)
        self.y -= 28

    def paragraph(
        self, text: str, *, size: float = 10.5, bold: bool = False, color: str = INK9
    ) -> None:
        font = "F2" if bold else "F1"
        for line in wrap(text, font, size, CONTENT_W):
            if not self._room(size + 5):
                return
            self._c.text(MARGIN, self.y - size, line, font, size, color)
            self.y -= size + 4.5
        self.y -= 3

    def bullets(self, items: list[str], *, size: float = 10.5) -> None:
        indent = 14.0
        for item in items:
            lines = wrap(item, "F1", size, CONTENT_W - indent)
            for i, line in enumerate(lines):
                if not self._room(size + 5):
                    return
                if i == 0:
                    self._c.fill_color(ACCENT)
                    self._c.rect(MARGIN + 3, self.y - size + 2.5, 3.2, 3.2)
                self._c.text(MARGIN + indent, self.y - size, line, "F1", size, INK9)
                self.y -= size + 4.5
            self.y -= 1.5
        self.y -= 2

    def key_values(self, rows: list[tuple[str, str]], *, size: float = 10) -> None:
        label_w = 128.0
        for key, value in rows:
            lines = wrap(value, "F2", size, CONTENT_W - label_w)
            if not self._room(len(lines) * (size + 4) + 2):
                return
            self._c.text(MARGIN, self.y - size, key, "F1", size, INK6)
            for line in lines:
                self._c.text(MARGIN + label_w, self.y - size, line, "F2", size, INK9)
                self.y -= size + 4
            self.y -= 2
        self.y -= 2

    def bars(self, rows: list[tuple[str, float, str]], *, size: float = 9.5) -> None:
        """Horizontal bars: ``(label, fraction 0..1, value text)``."""
        label_w, value_w = 150.0, 62.0
        track = CONTENT_W - label_w - value_w - 8
        for label, frac, value in rows:
            lab = wrap(label, "F1", size, label_w - 6)[0] if label else ""
            if not self._room(size + 9):
                return
            c = self._c
            c.text(MARGIN, self.y - size, lab, "F1", size, INK9)
            c.fill_color("#f4f4f5")
            c.rect(MARGIN + label_w, self.y - size, track, size - 1)
            c.fill_color("#2563eb")
            width = max(1.5, track * max(0.0, min(1.0, frac)))
            c.rect(MARGIN + label_w, self.y - size, width, size - 1)
            c.text(MARGIN + label_w + track + 8, self.y - size, value, "F2", size, INK9)
            self.y -= size + 7
        self.y -= 4

    def note(self, text: str) -> None:
        self.paragraph(text, size=9, color=INK6)

    # ---------------------------------------------------------------- output
    def render(self) -> bytes:
        n = len(self.pages)
        streams = []
        for i, page in enumerate(self.pages, start=1):
            c = page.canvas
            c.stroke_color(RULE)
            c.line(MARGIN, MARGIN + 18, PAGE_W - MARGIN, MARGIN + 18, 0.6)
            for j, line in enumerate(wrap(self.footer_note, "F1", 7.5, CONTENT_W - 70)[:2]):
                c.text(MARGIN, MARGIN + 6 - j * 9, line, "F1", 7.5, INK4)
            label = f"{self.page_label} {i}/{n}"
            c.text(PAGE_W - MARGIN - text_width(label, "F1", 8), MARGIN + 6, label, "F1", 8, INK4)
            streams.append(("\n".join(c.ops) + "\n").encode("ascii"))
        objects: list[bytes] = [b"", b"", b"", b""]  # catalog, pages, F1, F2
        kids = []
        page_objs: list[bytes] = []
        for i, content in enumerate(streams):
            page_id = 5 + 2 * i
            kids.append(f"{page_id} 0 R")
            page_objs.append(
                (
                    f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {_f(PAGE_W)} {_f(PAGE_H)}] "
                    f"/Resources << /Font << /F1 3 0 R /F2 4 0 R >> >> "
                    f"/Contents {page_id + 1} 0 R >>"
                ).encode()
            )
            page_objs.append(
                f"<< /Length {len(content)} >>\nstream\n".encode() + content + b"endstream"
            )
        objects[0] = b"<< /Type /Catalog /Pages 2 0 R >>"
        objects[1] = f"<< /Type /Pages /Kids [{' '.join(kids)}] /Count {len(kids)} >>".encode()
        objects[2] = (
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>"
        )
        objects[3] = (
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold "
            b"/Encoding /WinAnsiEncoding >>"
        )
        objects += page_objs
        title = _pdf_string(_encode(self.title))
        objects.append(f"<< /Title {title} /Producer (mlflow) >>".encode())
        out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
        offsets = []
        for num, body in enumerate(objects, start=1):
            offsets.append(len(out))
            out += f"{num} 0 obj\n".encode() + body + b"\nendobj\n"
        xref = len(out)
        out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
        for off in offsets:
            out += f"{off:010d} 00000 n \n".encode()
        out += (
            f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R /Info {len(objects)} 0 R >>\n"
            f"startxref\n{xref}\n%%EOF\n"
        ).encode()
        return bytes(out)
