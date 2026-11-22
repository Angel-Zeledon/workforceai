"""Outline the mlflow brand shapes from Geist SemiBold (600).

usage: python outline_logo.py <geist-latin-wght-normal.woff2> <outDir>
needs: fonttools, brotli, uharfbuzz (dev only). Writes logo-lockup.svg (wide, header/footer) and the stacked app icon: logo-tile.svg (wght 600) and logo-mark.svg (wght 700, for <=48px)
and glyphs.json (path data + bar geometry used by the TSX components).
"""
import io, json, sys
import uharfbuzz as hb
from fontTools.ttLib import TTFont
from fontTools.varLib.instancer import instantiateVariableFont
from fontTools.pens.svgPathPen import SVGPathPen
from fontTools.pens.transformPen import TransformPen
from fontTools.pens.boundsPen import BoundsPen

def set_weight(w):
    global font, upm, gs, order
    f = instantiateVariableFont(TTFont(sys.argv[1]), {"wght": w})
    f.flavor = None  # HarfBuzz needs plain TTF, not woff2
    buf = io.BytesIO(); f.save(buf)
    font = hb.Font(hb.Face(buf.getvalue()))
    upm = f["head"].unitsPerEm; gs = f.getGlyphSet(); order = f.getGlyphOrder()
set_weight(600)
fmt = lambda v: f"{v:.2f}".rstrip("0").rstrip(".")

def outline(text, size, ls, x0, base):
    """Return (path d, per-glyph bounds, advance incl. trailing ls) with text starting at x0."""
    b = hb.Buffer(); b.add_str(text); b.guess_segment_properties()
    hb.shape(font, b, {"kern": True, "liga": False})
    sc = size / upm; x = 0; paths = []; bounds = []
    for info, pos in zip(b.glyph_infos, b.glyph_positions):
        g = order[info.codepoint]; ox = x0 + x + pos.x_offset * sc
        sp = SVGPathPen(gs, fmt); gs[g].draw(TransformPen(sp, (sc, 0, 0, -sc, ox, base)))
        bp = BoundsPen(gs); gs[g].draw(TransformPen(bp, (sc, 0, 0, -sc, ox, base)))
        paths.append(sp.getCommands()); bounds.append(bp.bounds)
        x += pos.x_advance * sc + ls
    return " ".join(paths), bounds, x

def centered(text, size, ls, cx, base):
    _, _, adv = outline(text, size, ls, 0, base)
    return outline(text, size, ls, cx - adv / 2, base)

NAVY, INK, CYAN = "#0f1e45", "#f8fafc", "#22d3ee"
def svg(w, h, rx, d, bar):
    x, y, bw, bh = bar
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}" role="img" aria-label="mlflow">'
            f'<rect width="{w}" height="{h}" rx="{rx}" fill="{NAVY}"/><path fill="{INK}" d="{d}"/>'
            f'<rect x="{fmt(x)}" y="{fmt(y)}" width="{fmt(bw)}" height="{fmt(bh)}" rx="{fmt(bh/2)}" fill="{CYAN}"/></svg>')

out = sys.argv[2]; geo = {}

def svg_parts(w, h, rx, parts):
    inner = "".join(f'<path fill="{c}" d="{d}"/>' for d, c in parts)
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}" role="img" aria-label="mlflow">'
            f'<rect width="{w}" height="{h}" rx="{rx}" fill="{NAVY}"/>{inner}</svg>')

# 1. horizontal lockup 280x96 (word + cyan bar under "ml"), wght 600
W, H, size = 280, 96, 86
d, bb, adv = outline("mlflow", size, -3, 0, 0)
left, right = bb[0][0], bb[-1][2]; pad = (W - (right - left)) / 2
asc = -min(b[1] for b in bb)
gap, bh = 8, 7
top = (H - (asc + gap + bh)) / 2; base = top + asc
d, bb, _ = outline("mlflow", size, -3, pad - left, base)
bar = (bb[0][0], base + gap, bb[1][2] - bb[0][0], bh)
open(f"{out}/logo-lockup.svg", "w").write(svg(W, H, 21, d, bar)); geo["lockup"] = dict(d=d, bar=bar, w=W, h=H, rx=21)

# 2. stacked app icon 512: "ml" white over "flow" cyan, both left-aligned on the same ink edge
def stacked(wght, pad=60, leading=0.80, ls=-2):
    set_weight(wght)
    _, bb, _ = outline("flow", 100, ls * 100 / 100, 0, 0)
    size = 100 * (512 - 2 * pad) / (bb[-1][2] - bb[0][0])   # "flow" ink width fills the content box
    ls_ = ls * size / 100
    asc_f = -min(b[1] for b in outline("flow", size, ls_, 0, 0)[1])
    asc_m = -min(b[1] for b in outline("ml", size, ls_, 0, 0)[1])
    step = size * leading                                    # baseline-to-baseline
    block = asc_m + step                                     # top of "ml" to baseline of "flow" (no descenders)
    base1 = (512 - block) / 2 + asc_m; base2 = base1 + step
    parts = []
    for text, base, colour in (("ml", base1, INK), ("flow", base2, CYAN)):
        _, b0, _ = outline(text, size, ls_, 0, base)
        d, _, _ = outline(text, size, ls_, pad - b0[0][0], base)   # align first glyph's ink edge at x=pad
        parts.append((d, colour))
    return parts
for name, wght in (("tile", 600), ("mark", 700)):
    parts = stacked(wght)
    open(f"{out}/logo-{name}.svg", "w").write(svg_parts(512, 512, 113, parts))
    geo[name] = dict(parts=parts, w=512, h=512, rx=113)
json.dump(geo, open(f"{out}/glyphs.json", "w"))
