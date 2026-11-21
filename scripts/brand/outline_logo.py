import uharfbuzz as hb, io
from fontTools.ttLib import TTFont
from fontTools.varLib.instancer import instantiateVariableFont
from fontTools.pens.svgPathPen import SVGPathPen
from fontTools.pens.transformPen import TransformPen
from fontTools.pens.boundsPen import BoundsPen
import sys
src=sys.argv[1]  # path to geist-latin-wght-normal.woff2 (@fontsource-variable/geist)
f=TTFont(src); f=instantiateVariableFont(f,{"wght":600})
buf=io.BytesIO(); f.save(buf); data=buf.getvalue()
face=hb.Face(data); font=hb.Font(face)
b=hb.Buffer(); b.add_str("mlflow"); b.guess_segment_properties(); hb.shape(font,b,{"kern":True,"liga":False})
upm=f['head'].unitsPerEm; gs=f.getGlyphSet(); order=f.getGlyphOrder()
size=138; sc=size/upm; ls=-5
x=0; items=[]
for info,pos in zip(b.glyph_infos,b.glyph_positions):
    items.append((order[info.codepoint],x+pos.x_offset*sc)); x+=pos.x_advance*sc+ls
total=x-ls  # trailing spacing: browser adds after last too; center on visual advance incl ls
total_br=x
# browser centers incl trailing letter-spacing
x0=256-total_br/2
paths=[];bounds=[]
y=292
for (g,gx),ch in zip(items,"mlflow"):
    sp=SVGPathPen(gs,lambda v:f"{v:.2f}".rstrip('0').rstrip('.'))
    tp=TransformPen(sp,(sc,0,0,-sc,x0+gx,y)); gs[g].draw(tp)
    paths.append(sp.getCommands())
    bp=BoundsPen(gs); gs[g].draw(TransformPen(bp,(sc,0,0,-sc,x0+gx,y))); bounds.append(bp.bounds)
left=bounds[0][0]; right=bounds[1][2]
print(bounds[0],bounds[1],left,right)
d=" ".join(paths)
bar=f'<rect x="{left:.1f}" y="336" width="{right-left:.1f}" height="18" rx="9" fill="#22d3ee"/>'
inner=f'<path fill="#f8fafc" d="{d}"/>'+bar
tile=f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 512 512" width="512" height="512" role="img" aria-label="mlflow"><rect width="512" height="512" rx="113" fill="#0f1e45"/>{inner}</svg>'
open(sys.argv[2],"w").write(tile)

