"""Outline the mlflow brand shapes from Geist SemiBold (600).

usage: python outline_logo.py <geist-latin-wght-normal.woff2> <outDir>
needs: fonttools, brotli, uharfbuzz (dev only). Writes logo-tile.svg, logo-lockup.svg, logo-mark.svg
and glyphs.json (path data + bar geometry used by the TSX components).
"""
import io, json, sys
import uharfbuzz as hb
from fontTools.ttLib import TTFont
from fontTools.varLib.instancer import instantiateVariableFont
from fontTools.pens.svgPathPen import SVGPathPen
from fontTools.pens.transformPen import TransformPen
from fontTools.pens.boundsPen import BoundsPen

f = instantiateVariableFont(TTFont(sys.argv[1]), {"wght": 600})
f.flavor = None  # HarfBuzz needs plain TTF, not woff2
buf = io.BytesIO(); f.save(buf)
font = hb.Font(hb.Face(buf.getvalue()))
upm = f["head"].unitsPerEm; gs = f.getGlyphSet(); order = f.getGlyphOrder()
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
# 1. full tile 512 (word, bar under "ml")
d, bb, _ = centered("mlflow", 138, -5, 256, 292)
bar = (bb[0][0], 336, bb[1][2] - bb[0][0], 18)
open(f"{out}/logo-tile.svg", "w").write(svg(512, 512, 113, d, bar)); geo["tile"] = dict(d=d, bar=bar, w=512, h=512, rx=113)
# 2. horizontal lockup 280x96
W, H, size = 280, 96, 86
d, bb, adv = outline("mlflow", size, -3, 0, 0)
left, right = bb[0][0], bb[-1][2]; pad = (W - (right - left)) / 2
asc = -min(b[1] for b in bb)               # tallest glyph above baseline
gap, bh = 8, 7
top = (H - (asc + gap + bh)) / 2; base = top + asc
d, bb, _ = outline("mlflow", size, -3, pad - left, base)
bar = (bb[0][0], base + gap, bb[1][2] - bb[0][0], bh)
open(f"{out}/logo-lockup.svg", "w").write(svg(W, H, 21, d, bar)); geo["lockup"] = dict(d=d, bar=bar, w=W, h=H, rx=21)
# 3. small mark 512: bold "m" + bar
d, bb, _ = centered("m", 420, 0, 256, 0)
xh = -bb[0][1]; mw = bb[0][2] - bb[0][0]; gap, bh = 40, 28
top = (512 - (xh + gap + bh)) / 2; base = top + xh
d, bb, _ = centered("m", 420, 0, 256, base)
bar = (bb[0][0], base + gap, mw, bh)
open(f"{out}/logo-mark.svg", "w").write(svg(512, 512, 113, d, bar)); geo["mark"] = dict(d=d, bar=bar, w=512, h=512, rx=113)
json.dump(geo, open(f"{out}/glyphs.json", "w"))
