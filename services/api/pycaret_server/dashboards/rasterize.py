"""Draw a rendered dashboard as a PNG or a PDF with Pillow (no browser, no network, no scripts).

Runs as a child process (``python -m pycaret_server.dashboards.rasterize png|pdf``): the JSON payload comes
on stdin, the file leaves on stdout, and the parent bounds time and memory. Nothing in the payload is
evaluated; text is drawn as pixels, so a title cannot inject markup.
"""

from __future__ import annotations

import io
import json
import math
import re
import sys
from typing import Any

from PIL import Image, ImageDraw, ImageFont

from pycaret_server.dashboards import geo, themes

W = 1200
PAD = 24
GAP = 12
ROW_H = 150
BG = (247, 247, 248)
CARD = (255, 255, 255)
LINE = (228, 228, 231)
INK = (24, 24, 27)
MUTE = (82, 82, 91)
MAX_PX_HEIGHT = 12000
T = {
    "en": {"snapshot": "Dashboard exported {when}", "failed": "This panel could not be computed.", "nodata": "No data", "stale": "Stale data", "page": "Page {n} of {m}"},
    "es": {"snapshot": "Panel exportado el {when}", "failed": "No se pudo calcular este panel.", "nodata": "Sin datos", "stale": "Datos desactualizados", "page": "Página {n} de {m}"},
}


def _font(size: int) -> Any:
    return ImageFont.load_default(size=size)


def _rgb(h: str) -> tuple[int, int, int]:
    h = h.lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def _mix(c: tuple[int, int, int], t: float, base: tuple[int, int, int] = CARD) -> tuple[int, int, int]:
    t = max(0.0, min(1.0, t))
    return tuple(int(base[i] + (c[i] - base[i]) * t) for i in range(3))  # type: ignore[return-value]


def _fmt(v: Any, lang: str, unit: str | None = None, currency: str | None = None) -> str:
    if v is None:
        return "-"
    if isinstance(v, bool):
        return str(v)
    if isinstance(v, int | float):
        if unit == "percent":
            return f"{v * 100:.1f}%" if abs(v) <= 1 else f"{v:.1f}%"
        s = f"{v:,.0f}" if abs(v) >= 1000 or float(v).is_integer() else f"{v:,.2f}"
        if lang == "es":
            s = s.replace(",", "X").replace(".", ",").replace("X", ".")
        return f"{s} {currency}" if currency else s
    return str(v)


def _clip(draw: ImageDraw.ImageDraw, text: str, font: Any, width: int) -> str:
    if draw.textlength(text, font=font) <= width:
        return text
    while text and draw.textlength(text + "...", font=font) > width:
        text = text[:-1]
    return text + "..."


def _wrap(draw: ImageDraw.ImageDraw, text: str, font: Any, width: int) -> list[str]:
    lines: list[str] = []
    for para in text.split("\n"):
        cur = ""
        for word in para.split(" "):
            test = f"{cur} {word}".strip()
            if draw.textlength(test, font=font) <= width or not cur:
                cur = test
            else:
                lines.append(cur)
                cur = word
        lines.append(cur)
    return lines


def _path_polys(d: str) -> list[list[tuple[float, float]]]:
    polys: list[list[tuple[float, float]]] = []
    for ring in d.split("M")[1:]:
        pts = [tuple(map(float, p.split(","))) for p in re.split(r"[LZ]", ring) if "," in p]
        if len(pts) >= 3:
            polys.append(pts)  # type: ignore[arg-type]
    return polys


class Canvas:
    def __init__(self, payload: dict[str, Any]) -> None:
        self.p = payload
        self.lang = "es" if payload.get("lang") == "es" else "en"
        self.t = T[self.lang]
        self.colors = [_rgb(c) for c in themes.colors(payload.get("theme"))]

    # ---- panels (each draws inside the box x0,y0,x1,y1 of a card)

    def kpi(self, d: ImageDraw.ImageDraw, p: dict[str, Any], box: tuple[int, int, int, int]) -> None:
        x0, y0, x1, y1 = box
        tone = p.get("tone")
        color = _rgb(themes.TONE_COLORS[tone]) if tone in themes.TONE_COLORS else INK
        d.text((x0, y0 + (y1 - y0) // 2 - 24), _fmt(p.get("value"), self.lang, p.get("unit"), p.get("currency")), font=_font(44), fill=color)

    def gauge(self, d: ImageDraw.ImageDraw, p: dict[str, Any], box: tuple[int, int, int, int]) -> None:
        x0, y0, x1, y1 = box
        lo, hi = p.get("min", 0), p.get("max", 100)
        v = p.get("value") if isinstance(p.get("value"), int | float) else lo
        frac = 0 if hi == lo else max(0.0, min(1.0, (v - lo) / (hi - lo)))
        size = min(x1 - x0, (y1 - y0) * 2)
        cx, cy = (x0 + x1) // 2, y1 - 8
        r = size // 2 - 4
        bb = (cx - r, cy - r, cx + r, cy + r)
        d.arc(bb, 180, 360, fill=LINE, width=16)
        tone = p.get("tone")
        color = _rgb(themes.TONE_COLORS[tone]) if tone in themes.TONE_COLORS else self.colors[0]
        d.arc(bb, 180, 180 + 180 * frac, fill=color, width=16)
        txt = _fmt(v, self.lang, p.get("unit"), p.get("currency"))
        f = _font(26)
        d.text((cx - d.textlength(txt, font=f) / 2, cy - 40), txt, font=f, fill=INK)

    def table(self, d: ImageDraw.ImageDraw, p: dict[str, Any], box: tuple[int, int, int, int]) -> None:
        x0, y0, x1, _y1 = box
        cols, rows = p.get("columns") or [], p.get("rows") or []
        if not cols:
            return
        cw = (x1 - x0) // len(cols)
        f, fb = _font(13), _font(13)
        for i, c in enumerate(cols):
            d.text((x0 + i * cw, y0), _clip(d, str(c), fb, cw - 8), font=fb, fill=MUTE)
        tones = p.get("cell_tones") or []
        for r, row in enumerate(rows[:12]):
            y = y0 + 22 + r * 20
            d.line((x0, y - 3, x1, y - 3), fill=LINE)
            for i, v in enumerate(row[: len(cols)]):
                tone = tones[r][i] if r < len(tones) and i < len(tones[r]) else None
                col = _rgb(themes.TONE_COLORS[tone]) if tone in themes.TONE_COLORS else INK
                d.text((x0 + i * cw, y), _clip(d, _fmt(v, self.lang), f, cw - 8), font=f, fill=col)

    def _series(self, p: dict[str, Any]) -> tuple[list[str], list[tuple[str, list[float]]]]:
        cols, rows = p.get("columns") or [], p.get("rows") or []
        labels = [str(r[0]) for r in rows]
        series = []
        for name in p.get("series") or []:
            if name in cols:
                i = cols.index(name)
                series.append((name, [float(r[i]) if isinstance(r[i], int | float) else 0.0 for r in rows]))
        return labels, series

    def _axis(self, d: ImageDraw.ImageDraw, box: tuple[int, int, int, int], labels: list[str], top: float) -> tuple[int, int, int, int]:
        x0, y0, x1, y1 = box
        f = _font(11)
        plot = (x0 + 36, y0 + 4, x1, y1 - 18)
        d.line((plot[0], plot[1], plot[0], plot[3]), fill=LINE)
        d.line((plot[0], plot[3], plot[2], plot[3]), fill=LINE)
        d.text((x0, plot[1]), _fmt(top, self.lang), font=f, fill=MUTE)
        n = len(labels)
        if n:
            step = max(1, n // 8)
            w = (plot[2] - plot[0]) / n
            for i in range(0, n, step):
                d.text((plot[0] + i * w, y1 - 14), _clip(d, labels[i], f, int(w * step)), font=f, fill=MUTE)
        return plot

    def bars(self, d: ImageDraw.ImageDraw, p: dict[str, Any], box: tuple[int, int, int, int], stacked: bool = False) -> None:
        labels, series = self._series(p)
        if not labels or not series:
            return
        lines = set(p.get("line_series") or []) if p["kind"] == "combo" else set()
        bar_series = [s for s in series if s[0] not in lines]
        top = max([sum(v[i] for _n, v in bar_series) for i in range(len(labels))] if stacked else [max(v) for _n, v in series] or [1]) or 1
        plot = self._axis(d, box, labels, top)
        n = len(labels)
        w = (plot[2] - plot[0]) / n
        h = plot[3] - plot[1]
        ci = {s[0]: i for i, s in enumerate(series)}
        for i in range(n):
            acc = 0.0
            for k, (name, vals) in enumerate(bar_series):
                col = self.colors[ci[name] % len(self.colors)]
                if stacked:
                    y_top = plot[3] - (acc + max(vals[i], 0)) / top * h
                    y_bot = plot[3] - acc / top * h
                    d.rectangle((plot[0] + i * w + 2, y_top, plot[0] + (i + 1) * w - 2, y_bot), fill=col)
                    acc += max(vals[i], 0)
                else:
                    bw = (w - 4) / max(1, len(bar_series))
                    x = plot[0] + i * w + 2 + k * bw
                    d.rectangle((x, plot[3] - max(vals[i], 0) / top * h, x + bw - 1, plot[3]), fill=col)
        for name, vals in series:
            if name in lines:
                pts = [(plot[0] + (i + 0.5) * w, plot[3] - max(vals[i], 0) / top * h) for i in range(n)]
                if len(pts) > 1:
                    d.line(pts, fill=self.colors[ci[name] % len(self.colors)], width=3)

    def lines(self, d: ImageDraw.ImageDraw, p: dict[str, Any], box: tuple[int, int, int, int], area: bool = False, stacked: bool = False) -> None:
        labels, series = self._series(p)
        if not labels or not series:
            return
        n = len(labels)
        sums = [sum(max(v[i], 0) for _n, v in series) for i in range(n)]
        top = (max(sums) if stacked else max(max(v) for _n, v in series)) or 1
        plot = self._axis(d, box, labels, top)
        w = (plot[2] - plot[0]) / max(1, n - 1)
        h = plot[3] - plot[1]
        base = [0.0] * n
        for k, (_name, vals) in enumerate(series):
            col = self.colors[k % len(self.colors)]
            lo = base[:] if stacked else [0.0] * n
            hi = [lo[i] + max(vals[i], 0) for i in range(n)] if stacked else vals
            pts = [(plot[0] + i * w, plot[3] - hi[i] / top * h) for i in range(n)]
            if area or stacked:
                poly = pts + [(plot[0] + i * w, plot[3] - lo[i] / top * h) for i in range(n - 1, -1, -1)]
                d.polygon(poly, fill=_mix(col, 0.35))
            if len(pts) > 1:
                d.line(pts, fill=col, width=3)
            elif pts:
                d.ellipse((pts[0][0] - 3, pts[0][1] - 3, pts[0][0] + 3, pts[0][1] + 3), fill=col)
            if stacked:
                base = hi

    def pie(self, d: ImageDraw.ImageDraw, p: dict[str, Any], box: tuple[int, int, int, int]) -> None:
        labels, series = self._series(p)
        if not series:
            return
        vals = [max(v, 0) for v in series[0][1]]
        tot = sum(vals) or 1
        x0, y0, x1, y1 = box
        r = min(x1 - x0, y1 - y0) // 2 - 4
        bb = (x0, y0 + 4, x0 + 2 * r, y0 + 4 + 2 * r)
        a = -90.0
        f = _font(12)
        for i, v in enumerate(vals):
            sweep = 360 * v / tot
            if sweep > 0:
                d.pieslice(bb, a, a + sweep, fill=self.colors[i % len(self.colors)], outline=CARD)
            a += sweep
            ly = y0 + 6 + i * 16
            if ly < y1 - 10:
                d.rectangle((x0 + 2 * r + 16, ly + 2, x0 + 2 * r + 26, ly + 12), fill=self.colors[i % len(self.colors)])
                d.text((x0 + 2 * r + 32, ly), _clip(d, f"{labels[i]}  {v / tot * 100:.0f}%", f, x1 - x0 - 2 * r - 40), font=f, fill=INK)

    def scatter(self, d: ImageDraw.ImageDraw, p: dict[str, Any], box: tuple[int, int, int, int]) -> None:
        pts = p.get("points") or []
        if not pts:
            return
        xs, ys = [q["x"] for q in pts], [q["y"] for q in pts]
        lo_x, hi_x, lo_y, hi_y = min(xs), max(xs), min(ys), max(ys)
        plot = self._axis(d, box, [], hi_y)
        for q in pts:
            px = plot[0] + 6 + (q["x"] - lo_x) / ((hi_x - lo_x) or 1) * (plot[2] - plot[0] - 12)
            py = plot[3] - 6 - (q["y"] - lo_y) / ((hi_y - lo_y) or 1) * (plot[3] - plot[1] - 12)
            d.ellipse((px - 3, py - 3, px + 3, py + 3), fill=self.colors[0])

    def heat(self, d: ImageDraw.ImageDraw, p: dict[str, Any], box: tuple[int, int, int, int]) -> None:
        h = p.get("heat")
        if not h or not h.get("values"):
            return
        x0, y0, x1, y1 = box
        ys, xs, vals = h["ys"], h["xs"], h["values"]
        flat = [v for row in vals for v in row if isinstance(v, int | float)]
        if not flat:
            return
        lo, hi = min(flat), max(flat)
        lab_w = 90
        cw = (x1 - x0 - lab_w) / max(1, len(xs))
        ch = min(20, (y1 - y0 - 16) / max(1, len(ys)))
        f = _font(10)
        for j, x in enumerate(xs[: int(cw > 12 and len(xs))]):
            if j % max(1, int(30 // max(cw, 1))) == 0:
                d.text((x0 + lab_w + j * cw, y0), _clip(d, str(x), f, int(cw * 3)), font=f, fill=MUTE)
        for i, y in enumerate(ys):
            yy = y0 + 14 + i * ch
            d.text((x0, yy), _clip(d, str(y), f, lab_w - 6), font=f, fill=MUTE)
            for j, v in enumerate(vals[i]):
                if isinstance(v, int | float):
                    t = 0.1 + 0.9 * ((v - lo) / ((hi - lo) or 1))
                    d.rectangle((x0 + lab_w + j * cw, yy, x0 + lab_w + (j + 1) * cw - 1, yy + ch - 1), fill=_mix(self.colors[0], t))

    def funnel(self, d: ImageDraw.ImageDraw, p: dict[str, Any], box: tuple[int, int, int, int]) -> None:
        steps = p.get("steps") or []
        if not steps:
            return
        x0, y0, x1, y1 = box
        top = max(s["value"] for s in steps) or 1
        bh = min(28, (y1 - y0) / len(steps) - 4)
        f = _font(12)
        mid = (x0 + x1) / 2
        for i, s in enumerate(steps):
            w = max(4, (x1 - x0) * s["value"] / top)
            y = y0 + i * (bh + 4)
            d.rectangle((mid - w / 2, y, mid + w / 2, y + bh), fill=_mix(self.colors[0], 1 - i * 0.6 / len(steps)))
            d.text((x0, y + 2), _clip(d, f"{s['label']}: {_fmt(s['value'], self.lang)}", f, int((x1 - x0) / 2)), font=f, fill=INK if w < (x1 - x0) * 0.4 else (255, 255, 255))

    def map(self, d: ImageDraw.ImageDraw, p: dict[str, Any], box: tuple[int, int, int, int]) -> None:
        region = p.get("map_region") or "world"
        try:
            gm = geo.load(region)
        except (KeyError, OSError):
            return
        vals = {r["id"]: r["value"] for r in p.get("regions") or []}
        top = max([abs(v) for v in vals.values()] or [1]) or 1
        x0, y0, x1, y1 = box
        vw, vh = gm["viewBox"][2], gm["viewBox"][3]
        s = min((x1 - x0) / vw, (y1 - y0) / vh)
        for f in gm["features"]:
            v = vals.get(f["id"])
            fill = _mix(self.colors[0], 0.15 + 0.85 * abs(v) / top) if v is not None else (234, 234, 238)
            for poly in _path_polys(f["d"]):
                d.polygon([(x0 + a * s, y0 + b * s) for a, b in poly], fill=fill, outline=CARD)

    def body(self, d: ImageDraw.ImageDraw, p: dict[str, Any], box: tuple[int, int, int, int]) -> None:
        k = p.get("kind")
        if p.get("failed"):
            d.text((box[0], box[1]), self.t["failed"], font=_font(13), fill=MUTE)
        elif k == "text":
            f = _font(14)
            for i, ln in enumerate(_wrap(d, p.get("text") or "", f, box[2] - box[0])[:14]):
                d.text((box[0], box[1] + i * 18), ln, font=f, fill=INK)
        elif k == "kpi":
            self.kpi(d, p, box)
        elif k == "gauge":
            self.gauge(d, p, box)
        elif k == "table":
            self.table(d, p, box)
        elif k in ("bar", "combo"):
            self.bars(d, p, box)
        elif k == "stacked_bar":
            self.bars(d, p, box, stacked=True)
        elif k == "line":
            self.lines(d, p, box)
        elif k == "area":
            self.lines(d, p, box, area=True)
        elif k == "stacked_area":
            self.lines(d, p, box, stacked=True)
        elif k == "pie":
            self.pie(d, p, box)
        elif k == "scatter":
            self.scatter(d, p, box)
        elif k in ("heatmap", "retention"):
            self.heat(d, p, box)
        elif k == "funnel":
            self.funnel(d, p, box)
        elif k == "map":
            self.map(d, p, box)

    # ---- page

    def layout(self) -> list[tuple[dict[str, Any], int, int, int, int]]:
        """``(panel, x, y, w, h)`` with panels flowing left to right across 12 columns."""
        usable = W - 2 * PAD
        unit = (usable - 11 * GAP) / 12
        y = PAD + 70
        x_col = 0
        row_h = 0
        out = []
        for p in self.p["panels"]:
            span = max(1, min(12, int(p.get("width", 6))))
            if x_col + span > 12:
                y += row_h + GAP
                x_col, row_h = 0, 0
            h = ROW_H * max(1, min(4, int(p.get("height", 2)))) + (0 if p.get("kind") != "text" else 0)
            x = PAD + int(x_col * (unit + GAP))
            w = int(span * unit + (span - 1) * GAP)
            out.append((p, x, y, w, h))
            x_col += span
            row_h = max(row_h, h)
        self.height = min(MAX_PX_HEIGHT, y + row_h + PAD + 20)
        return out

    def render(self) -> Image.Image:
        items = self.layout()
        img = Image.new("RGB", (W, self.height), BG)
        d = ImageDraw.Draw(img)
        d.text((PAD, PAD), _clip(d, self.p.get("title") or "", _font(28), W - 2 * PAD), font=_font(28), fill=INK)
        sub = self.p.get("description") or self.t["snapshot"].format(when=(self.p.get("generated_at") or "")[:10])
        d.text((PAD, PAD + 36), _clip(d, sub, _font(13), W - 2 * PAD), font=_font(13), fill=MUTE)
        chips = " | ".join(f"{f['label']}: {f['value']}" for f in self.p.get("filters") or [] if isinstance(f.get("value"), str))
        if chips:
            d.text((PAD, PAD + 54), _clip(d, chips, _font(12), W - 2 * PAD), font=_font(12), fill=MUTE)
        for p, x, y, w, h in items:
            if y > self.height:
                break
            d.rounded_rectangle((x, y, x + w, y + h), radius=8, fill=CARD, outline=LINE)
            if p.get("title"):
                d.text((x + 12, y + 10), _clip(d, p["title"], _font(13), w - 24), font=_font(13), fill=MUTE)
            top = y + (34 if p.get("title") else 12)
            self.body(d, p, (x + 12, top, x + w - 12, y + h - (24 if p.get("stale") else 10)))
            if p.get("stale"):
                d.text((x + 12, y + h - 20), self.t["stale"], font=_font(11), fill=_rgb(themes.TONE_COLORS["warn"]))
        return img


def to_png(payload: dict[str, Any]) -> bytes:
    buf = io.BytesIO()
    Canvas(payload).render().save(buf, "PNG", optimize=True)
    return buf.getvalue()


def to_pdf(payload: dict[str, Any]) -> bytes:
    img = Canvas(payload).render()
    page_h = int(W * 297 / 210)
    pages = [img.crop((0, y, W, min(img.height, y + page_h))) for y in range(0, img.height, page_h)]
    buf = io.BytesIO()
    pages[0].save(buf, "PDF", resolution=W / 8.27, save_all=True, append_images=pages[1:], title=str(payload.get("title") or "")[:120])
    return buf.getvalue()


def _limit_memory() -> None:
    """Cap the address space (Linux); a kernel that refuses a lower limit keeps the time limit of the parent."""
    import os

    try:
        import resource

        mb = int(os.environ.get("PYCARET_EXPORT_MEMORY_MB", "0"))
        if mb > 0:
            resource.setrlimit(resource.RLIMIT_AS, (mb * 1024 * 1024, mb * 1024 * 1024))
    except (ImportError, ValueError, OSError):
        pass


def main(argv: list[str]) -> int:
    _limit_memory()
    fmt = argv[1] if len(argv) > 1 else "png"
    payload = json.loads(sys.stdin.buffer.read())
    data = to_pdf(payload) if fmt == "pdf" else to_png(payload)
    sys.stdout.buffer.write(data)
    sys.stdout.buffer.flush()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
