"""Small multi-page A4 PDF writer on top of the certificate PDF primitives.

Same hand-written PDF (Helvetica, WinAnsi, no dependency) as
``pycaret_server.academy.pdf``; this module only adds flowing text, bullets,
key/value rows, horizontal bar charts, page footers and page breaks.
"""

from __future__ import annotations

import zlib
from dataclasses import dataclass, field

from pycaret_server.academy.pdf import _Canvas, _encode, _f, _pdf_string, text_width

PAGE_W, PAGE_H = 595.0, 842.0
MARGIN = 54.0
CONTENT_W = PAGE_W - 2 * MARGIN
MAX_PAGES = 6

INK9, INK6, INK4, ACCENT, RULE = "#09090b", "#52525b", "#a1a1aa", "#1d4ed8", "#e4e4e7"


@dataclass
class _Logo:
    """A client's logo for the PDF: raw RGB pixels plus a soft mask (the alpha channel)."""

    width: int
    height: int
    rgb: bytes
    alpha: bytes

    @classmethod
    def from_png(cls, png: bytes, max_side: int = 240) -> _Logo | None:
        """The stored PNG, shrunk to ``max_side`` px; ``None`` when it cannot be read."""
        try:
            from io import BytesIO

            from PIL import Image

            img = Image.open(BytesIO(png), formats=["PNG"])
            img.load()
            img = img.convert("RGBA")
            img.thumbnail((max_side, max_side))
            return cls(
                img.width, img.height, img.convert("RGB").tobytes(), img.getchannel("A").tobytes()
            )
        except Exception:  # noqa: BLE001 - a bad logo just means a report without one
            return None

    def objects(self, *, mask_ref: int) -> list[bytes]:
        rgb, alpha = zlib.compress(self.rgb), zlib.compress(self.alpha)
        image = (
            f"<< /Type /XObject /Subtype /Image /Width {self.width} /Height {self.height} "
            f"/ColorSpace /DeviceRGB /BitsPerComponent 8 /Filter /FlateDecode "
            f"/SMask {mask_ref} 0 R /Length {len(rgb)} >>\nstream\n"
        ).encode() + rgb + b"\nendstream"
        mask = (
            f"<< /Type /XObject /Subtype /Image /Width {self.width} /Height {self.height} "
            f"/ColorSpace /DeviceGray /BitsPerComponent 8 /Filter /FlateDecode "
            f"/Length {len(alpha)} >>\nstream\n"
        ).encode() + alpha + b"\nendstream"
        return [image, mask]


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

    def __init__(
        self,
        *,
        title: str,
        brand: str,
        footer_note: str,
        page_label: str,
        compact: bool = False,
        accent: str | None = None,
        logo: _Logo | None = None,
        white_label: bool = False,
        max_pages: int = MAX_PAGES,
    ) -> None:
        self.max_pages = max_pages
        self.k = 0.93 if compact else 1.0
        self.max_pages = max_pages
        # White label (agency mode): the client's colour and logo replace the product's.
        self.accent = accent or ACCENT
        self.logo = logo
        self.white_label = white_label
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
        if len(self.pages) >= self.max_pages:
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

    def ensure_room(self, height: float) -> None:
        """Keep the next block of ``height`` points together on one page."""
        self._room(height)

    def fill_of_last_page(self) -> float:
        """Share (0..1) of the last page's writable height already used."""
        top, bottom = PAGE_H - MARGIN, MARGIN + 28
        return max(0.0, min(1.0, (top - self.y) / (top - bottom)))

    # ---------------------------------------------------------------- blocks
    def title_block(self, title: str, subtitle: str) -> None:
        c = self._c
        if self.white_label:
            c.fill_color(self.accent)
            c.rect(0, PAGE_H - 10, PAGE_W, 10)
        else:
            c.gradient_bar(0, PAGE_H - 10, PAGE_W, 10, "#2563eb", "#06b6d4")
        text_x = MARGIN + 46
        if self.logo is not None:
            box_w, box_h = 120.0, 34.0
            scale = min(box_w / self.logo.width, box_h / self.logo.height)
            w, h = self.logo.width * scale, self.logo.height * scale
            c.ops.append(f"q {_f(w)} 0 0 {_f(h)} {_f(MARGIN)} {_f(PAGE_H - MARGIN - 34)} cm /Im1 Do Q")
            text_x = MARGIN + w + 12
        elif not self.white_label:
            c.tile(MARGIN, PAGE_H - MARGIN - 34, 34)
        else:
            text_x = MARGIN
        c.text(text_x, PAGE_H - MARGIN - 8, self.brand.upper(), "F2", 9, INK4)
        self.y = PAGE_H - MARGIN - 52
        for line in wrap(title, "F2", 22, CONTENT_W):
            c.text(MARGIN, self.y - 16, line, "F2", 22, INK9)
            self.y -= 27
        for line in wrap(subtitle, "F1", 10.5, CONTENT_W):
            c.text(MARGIN, self.y - 8, line, "F1", 10.5, INK6)
            self.y -= 14
        self.y -= 8

    def heading(self, text: str) -> None:
        if not self._room(70):
            return
        self.y -= 10 * self.k
        self._c.text(MARGIN, self.y - 12, text, "F2", 13.5, self.accent)
        self._c.stroke_color(RULE)
        self._c.line(MARGIN, self.y - 18, PAGE_W - MARGIN, self.y - 18, 0.8)
        self.y -= 28 * self.k

    def paragraph(
        self, text: str, *, size: float | None = None, bold: bool = False, color: str = INK9
    ) -> None:
        size = (size or 10.5) * self.k
        font = "F2" if bold else "F1"
        for line in wrap(text, font, size, CONTENT_W):
            if not self._room(size + 5):
                return
            self._c.text(MARGIN, self.y - size, line, font, size, color)
            self.y -= size + 4.5
        self.y -= 3

    def bullets(self, items: list[str], *, size: float | None = None) -> None:
        size = (size or 10.5) * self.k
        indent = 14.0
        for item in items:
            lines = wrap(item, "F1", size, CONTENT_W - indent)
            for i, line in enumerate(lines):
                if not self._room(size + 5):
                    return
                if i == 0:
                    self._c.fill_color(self.accent)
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

    def table(
        self,
        header: list[str],
        rows: list[list[str]],
        widths: list[float],
        *,
        size: float = 8.5,
        marks: list[str | None] | None = None,
    ) -> None:
        """A simple grid: bold header, one line per cell (clipped to its width).

        ``widths`` are shares of the content width; ``marks`` an optional colour
        per row drawn as a small square before the first cell (traffic lights).
        A header is repeated on every new page the table runs onto.
        """
        total = sum(widths) or 1.0
        cols = [CONTENT_W * w / total for w in widths]
        pad = 10.0 if marks else 0.0
        line_h = size + 6

        def clip(text: str, width: float, font: str) -> str:
            s = str(text)
            if text_width(s, font, size) <= width:
                return s
            while s and text_width(s + "...", font, size) > width:
                s = s[:-1]
            return s + "..."

        def draw_header() -> None:
            c = self._c
            c.fill_color("#f4f4f5")
            c.rect(MARGIN, self.y - line_h + 2, CONTENT_W, line_h)
            x = MARGIN
            for i, (h, w) in enumerate(zip(header, cols, strict=False)):
                off = pad if i == 0 else 0.0
                c.text(x + 3 + off, self.y - size - 1, clip(h, w - 6 - off, "F2"), "F2", size, INK6)
                x += w
            self.y -= line_h

        if not self._room(line_h * 2):
            return
        draw_header()
        for r, row in enumerate(rows):
            if self.y - line_h < MARGIN + 28:
                if not self._new_page():
                    return
                draw_header()
            c = self._c
            x = MARGIN
            if marks and r < len(marks) and marks[r]:
                c.fill_color(marks[r])
                c.rect(MARGIN + 3, self.y - size + 0.5, 6, 6)
            for i, (cell, w) in enumerate(zip(row, cols, strict=False)):
                off = pad if i == 0 else 0.0
                c.text(x + 3 + off, self.y - size - 1, clip(cell, w - 6 - off, "F1"), "F1", size, INK9)
                x += w
            c.stroke_color(RULE)
            c.line(MARGIN, self.y - line_h + 2, PAGE_W - MARGIN, self.y - line_h + 2, 0.3)
            self.y -= line_h
        self.y -= 6

    def note(self, text: str, *, size: float = 9) -> None:
        self.paragraph(text, size=size, color=INK6)

    def line_chart(
        self,
        history: list[float],
        actual: list[float],
        forecast: list[float],
        *,
        labels: tuple[str, str] | None = None,
        legend: tuple[str, str, str] = ("", "", ""),
        height: float = 120.0,
    ) -> None:
        """History (grey) followed by the real values (dark) and the forecast (blue)."""
        n = len(history) + len(actual)
        if n < 2 or not forecast or not self._room(height + 46):
            return
        c = self._c
        left, w = MARGIN + 4, CONTENT_W - 8
        top = self.y
        base = top - height
        vals = history + actual + forecast
        lo, hi = min(vals), max(vals)
        span = (hi - lo) or 1.0
        lo -= span * 0.05
        span *= 1.1

        def px(i: int) -> float:
            return left + w * i / max(1, n - 1)

        def py(v: float) -> float:
            return base + height * (v - lo) / span

        c.fill_color("#fafafa")
        c.rect(left, base, w, height)
        c.stroke_color(RULE)
        c.line(left, base, left + w, base, 0.6)
        for frac in (0.25, 0.5, 0.75):
            c.line(left, base + height * frac, left + w, base + height * frac, 0.3)

        def poly(points: list[tuple[float, float]], color: str, width: float) -> None:
            c.stroke_color(color)
            for (x1, y1), (x2, y2) in zip(points, points[1:], strict=False):
                c.line(x1, y1, x2, y2, width)

        hist_pts = [(px(i), py(v)) for i, v in enumerate(history)]
        act_pts = [(px(len(history) + i), py(v)) for i, v in enumerate(actual)]
        if hist_pts and act_pts:
            hist_pts.append(act_pts[0])
        poly(hist_pts, "#a1a1aa", 1.1)
        poly(act_pts, INK9, 1.5)
        poly([(px(len(history) + i), py(v)) for i, v in enumerate(forecast)], "#2563eb", 1.5)
        self.y = base - 11
        if labels:
            c.text(left, self.y - 6, labels[0], "F1", 8, INK6)
            c.text(left + w - text_width(labels[1], "F1", 8), self.y - 6, labels[1], "F1", 8, INK6)
        self.y -= 13
        x = left
        for color, text in zip(("#a1a1aa", INK9, "#2563eb"), legend, strict=True):
            if not text:
                continue
            c.stroke_color(color)
            c.line(x, self.y - 4, x + 14, self.y - 4, 2)
            c.text(x + 18, self.y - 7, text, "F1", 8, INK6)
            x += 28 + text_width(text, "F1", 8)
        self.y -= 16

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
        image_ref = 5 + 2 * n  # the logo (and its soft mask) follow the pages
        kids = []
        page_objs: list[bytes] = []
        for i, content in enumerate(streams):
            page_id = 5 + 2 * i
            kids.append(f"{page_id} 0 R")
            page_objs.append(
                (
                    f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {_f(PAGE_W)} {_f(PAGE_H)}] "
                    f"/Resources << /Font << /F1 3 0 R /F2 4 0 R >>"
                    f"{f' /XObject << /Im1 {image_ref} 0 R >>' if self.logo else ''} >> "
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
        if self.logo is not None:
            objects += self.logo.objects(mask_ref=image_ref + 1)
        title = _pdf_string(_encode(self.title))
        objects.append(f"<< /Title {title} /Producer (mymlflow) >>".encode())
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
