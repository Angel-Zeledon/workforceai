"""The public page of a dashboard share: one self-contained HTML document, no scripts, every value escaped.

Bars use ``<meter>`` (no inline styles, so the strict policy that allows one constant stylesheet still holds).
"""

from __future__ import annotations

from typing import Any

from pycaret_server.agency import html as brand_html
from pycaret_server.dashboards import geo, themes
from pycaret_server.sharing import page as share_page

CSS = """
:root{color-scheme:light dark;--bg:#f7f7f8;--card:#fff;--line:#ececef;--ink:#18181b;--mute:#52525b;--acc:#2563eb}
@media (prefers-color-scheme:dark){:root{--bg:#09090b;--card:#18181b;--line:#27272a;--ink:#fafafa;--mute:#a1a1aa;--acc:#60a5fa}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:15px/1.5 system-ui,sans-serif}
main{max-width:1100px;margin:0 auto;padding:24px 16px}h1{font-size:24px;margin:0 0 4px}.sub{color:var(--mute);margin:0 0 16px}
.chips{display:flex;flex-wrap:wrap;gap:6px;margin:0 0 16px}.chip{border:1px solid var(--line);border-radius:999px;padding:2px 10px;font-size:12px;color:var(--mute)}
.grid{display:grid;grid-template-columns:repeat(12,1fr);gap:12px}.card{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:14px;overflow:auto;grid-column:span 12}
@media (min-width:720px){.w1{grid-column:span 1}.w2{grid-column:span 2}.w3{grid-column:span 3}.w4{grid-column:span 4}.w5{grid-column:span 5}.w6{grid-column:span 6}.w7{grid-column:span 7}.w8{grid-column:span 8}.w9{grid-column:span 9}.w10{grid-column:span 10}.w11{grid-column:span 11}.w12{grid-column:span 12}}
.card h2{font-size:13px;color:var(--mute);margin:0 0 8px;font-weight:600}.kpi{font-size:34px;font-weight:700}
table{border-collapse:collapse;width:100%;font-size:13px}th,td{text-align:left;padding:4px 8px;border-bottom:1px solid var(--line)}td.n{text-align:right;font-variant-numeric:tabular-nums}
meter{width:100%;height:10px}.err{color:var(--mute);font-style:italic}.txt{white-space:pre-wrap}footer{margin-top:24px;color:var(--mute);font-size:12px}
.gone{max-width:480px;margin:20vh auto;text-align:center}
.tone-good{color:#15803d}.tone-warn{color:#b45309}.tone-bad{color:#b91c1c}.tone-info{color:#1d4ed8}.tone-muted{color:#71717a}
.stale{display:inline-block;margin-top:6px;font-size:12px;color:#b45309;border:1px solid #b45309;border-radius:999px;padding:0 8px}
svg{width:100%;height:auto;max-height:260px}.ax{stroke:var(--line);fill:none}.lb{fill:var(--mute);font-size:9px}
"""
# Small screens: a panel can be hidden (``mh``) and the order of the rest is the author's (``o<n>``).
CSS += "@media (max-width:719px){.mh{display:none}" + "".join(f".o{n}{{order:{n}}}" for n in range(1, 100)) + "}"
CSP = brand_html.csp_for(share_page.CSP, share_page.CSS_HASH, CSS)

T = {
    "en": {
        "gone_t": "This link is not available",
        "gone_p": "It may have expired or been turned off by its owner.",
        "failed": "This panel could not be computed.",
        "shared": "Snapshot taken {when}",
        "foot": "Read-only snapshot. Values are frozen at the time the link was made.",
        "empty": "No data",
        "filters": "Filters",
        "to": "to",
        "last": "last {n} days",
        "stale": "Data may be out of date",
    },
    "es": {
        "gone_t": "Este enlace no está disponible",
        "gone_p": "Puede haber caducado o su propietario lo ha desactivado.",
        "failed": "No se pudo calcular este panel.",
        "shared": "Instantánea del {when}",
        "foot": "Instantánea de solo lectura. Los valores quedan fijos en el momento de crear el enlace.",
        "empty": "Sin datos",
        "filters": "Filtros",
        "to": "a",
        "last": "últimos {n} días",
        "stale": "Los datos pueden estar desactualizados",
    },
}


def _fmt(v: Any, lang: str) -> str:
    if v is None:
        return "-"
    if isinstance(v, bool):
        return ("sí" if v else "no") if lang == "es" else ("yes" if v else "no")
    if isinstance(v, int):
        return f"{v:,}".replace(",", ".") if lang == "es" else f"{v:,}"
    if isinstance(v, float):
        s = f"{v:,.2f}" if abs(v) >= 1000 else f"{v:.4g}"
        return s.translate(str.maketrans(",.", ".,")) if lang == "es" else s
    return str(v)


def _table(p: dict[str, Any], lang: str) -> str:
    cols, kinds, rows = p.get("columns") or [], p.get("kinds") or {}, p.get("rows") or []
    if not rows:
        return f'<p class="err">{share_page.escape(T[lang]["empty"])}</p>'
    head = "".join(f"<th>{share_page.escape(c)}</th>" for c in cols)
    tones = p.get("cell_tones") or []

    def cls(ri: int, ci: int, c: str) -> str:
        names = ["n"] if kinds.get(c) == "numeric" else []
        tone = tones[ri][ci] if ri < len(tones) and ci < len(tones[ri]) else None
        if tone in themes.TONE_COLORS:
            names.append(f"tone-{tone}")
        return " ".join(names)

    body = "".join(
        "<tr>"
        + "".join(
            f'<td class="{cls(ri, ci, c)}">{share_page.escape(_fmt(v, lang))}</td>'
            for ci, (c, v) in enumerate(zip(cols, r, strict=False))
        )
        + "</tr>"
        for ri, r in enumerate(rows)
    )
    return f"<table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>"


def _bars(p: dict[str, Any], lang: str) -> str:
    cols, rows = p.get("columns") or [], p.get("rows") or []
    series = p.get("series") or []
    if not rows or not series:
        return f'<p class="err">{share_page.escape(T[lang]["empty"])}</p>'
    idx = cols.index(series[0])
    values = [abs(float(r[idx])) if isinstance(r[idx], (int, float)) else 0.0 for r in rows]
    top = max(values) or 1.0
    total = sum(values) or 1.0
    out = ["<table><tbody>"]
    for r, v in zip(rows, values, strict=False):
        label = share_page.escape(r[0])
        shown = share_page.escape(_fmt(r[idx], lang))
        extra = f" ({v / total:.0%})" if p.get("kind") == "pie" else ""
        out.append(
            f'<tr><td>{label}</td><td><meter min="0" max="{top:.6g}" value="{v:.6g}"></meter></td>'
            f'<td class="n">{shown}{extra}</td></tr>'
        )
    out.append("</tbody></table>")
    return "".join(out)


def _series(p: dict[str, Any]) -> tuple[list[str], list[tuple[str, list[float]]]]:
    cols, rows = p.get("columns") or [], p.get("rows") or []
    labels = [str(r[0]) for r in rows]
    out = []
    for name in p.get("series") or []:
        if name in cols:
            i = cols.index(name)
            out.append((name, [float(r[i]) if isinstance(r[i], (int, float)) and not isinstance(r[i], bool) else 0.0 for r in rows]))
    return labels, out


def _f(x: float) -> str:
    return f"{x:.1f}"


def _svg(inner: str, label: str, height: int = 120) -> str:
    return f'<svg viewBox="0 0 300 {height}" role="img" aria-label="{share_page.escape(label)}">{inner}</svg>'


def _lines(p: dict[str, Any], lang: str, colors: list[str]) -> str:
    labels, series = _series(p)
    if not labels or not series:
        return f'<p class="err">{share_page.escape(T[lang]["empty"])}</p>'
    n = len(labels)
    kind = p["kind"]
    stacked = kind in ("stacked_area", "stacked_bar")
    top = (max(sum(max(v[i], 0) for _n, v in series) for i in range(n)) if stacked else max(max(v) for _n, v in series)) or 1.0
    x0, y0, x1, y1 = 4.0, 6.0, 296.0, 100.0
    inner = f'<path class="ax" d="M{x0},{y0}V{y1}H{x1}"/>'
    base = [0.0] * n
    bars = kind in ("bar", "stacked_bar", "combo")
    line_names = set(p.get("line_series") or []) if kind == "combo" else set()
    bar_series = [s for s in series if s[0] not in line_names] if bars else []
    w = (x1 - x0) / n
    for k, (name, vals) in enumerate(series):
        col = colors[k % len(colors)]
        if bars and name not in line_names:
            for i in range(n):
                v = max(vals[i], 0)
                if kind == "stacked_bar":
                    h = v / top * (y1 - y0)
                    inner += f'<rect x="{_f(x0 + i * w + 1)}" y="{_f(y1 - base[i] / top * (y1 - y0) - h)}" width="{_f(max(w - 2, 1))}" height="{_f(h)}" fill="{col}"/>'
                    base[i] += v
                else:
                    bw = (w - 2) / max(1, len(bar_series))
                    kk = [b[0] for b in bar_series].index(name)
                    h = v / top * (y1 - y0)
                    inner += f'<rect x="{_f(x0 + i * w + 1 + kk * bw)}" y="{_f(y1 - h)}" width="{_f(max(bw - 1, 1))}" height="{_f(h)}" fill="{col}"/>'
            continue
        step = (x1 - x0) / max(1, n - 1)
        hi = [base[i] + max(vals[i], 0) for i in range(n)] if stacked else vals
        pts = " ".join(f"{_f(x0 + i * step)},{_f(y1 - hi[i] / top * (y1 - y0))}" for i in range(n))
        if kind in ("area", "stacked_area"):
            lo = base[:] if stacked else [0.0] * n
            back = " ".join(f"{_f(x0 + i * step)},{_f(y1 - lo[i] / top * (y1 - y0))}" for i in range(n - 1, -1, -1))
            inner += f'<polygon points="{pts} {back}" fill="{col}" fill-opacity="0.3"/>'
        inner += f'<polyline points="{pts}" fill="none" stroke="{col}" stroke-width="2"/>'
        if stacked:
            base = hi
    inner += f'<text class="lb" x="{x0}" y="116">{share_page.escape(labels[0][:24])}</text><text class="lb" x="{x1}" y="116" text-anchor="end">{share_page.escape(labels[-1][:24])}</text>'
    summary = f"{p.get('title') or ''}: " + ", ".join(f"{share_page.escape(l)} {share_page.escape(_fmt(series[0][1][i], lang))}" for i, l in enumerate(labels[:8]))
    return _svg(inner, summary)


def _pie(p: dict[str, Any], lang: str, colors: list[str]) -> str:
    import math

    labels, series = _series(p)
    if not series:
        return f'<p class="err">{share_page.escape(T[lang]["empty"])}</p>'
    vals = [max(v, 0) for v in series[0][1]]
    tot = sum(vals) or 1.0
    a = -math.pi / 2
    inner = ""
    for i, v in enumerate(vals):
        sweep = 2 * math.pi * v / tot
        if sweep <= 0:
            continue
        b = a + sweep
        x0, y0, x1, y1 = 60 + 50 * math.cos(a), 60 + 50 * math.sin(a), 60 + 50 * math.cos(b), 60 + 50 * math.sin(b)
        large = 1 if sweep > math.pi else 0
        inner += f'<path d="M60,60L{_f(x0)},{_f(y0)}A50,50 0 {large} 1 {_f(x1)},{_f(y1)}Z" fill="{colors[i % len(colors)]}" stroke="#fff" stroke-width="0.5"/>'
        inner += f'<rect x="130" y="{8 + i * 13}" width="8" height="8" fill="{colors[i % len(colors)]}"/><text class="lb" x="142" y="{15 + i * 13}">{share_page.escape(labels[i][:22])} {v / tot:.0%}</text>'
        a = b
    return _svg(inner, p.get("title") or "", 120)


def _scatter(p: dict[str, Any], lang: str, colors: list[str]) -> str:
    pts = p.get("points") or []
    if not pts:
        return f'<p class="err">{share_page.escape(T[lang]["empty"])}</p>'
    xs, ys = [q["x"] for q in pts], [q["y"] for q in pts]
    lx, hx, ly, hy = min(xs), max(xs), min(ys), max(ys)
    inner = '<path class="ax" d="M4,6V100H296"/>'
    for q in pts:
        cx = 8 + (q["x"] - lx) / ((hx - lx) or 1) * 284
        cy = 96 - (q["y"] - ly) / ((hy - ly) or 1) * 86
        inner += f'<circle cx="{_f(cx)}" cy="{_f(cy)}" r="2.5" fill="{colors[0]}" fill-opacity="0.7"/>'
    return _svg(inner, p.get("title") or "")


def _heat(p: dict[str, Any], lang: str, colors: list[str]) -> str:
    h = p.get("heat")
    flat = [v for row in (h or {}).get("values", []) for v in row if isinstance(v, (int, float))]
    if not h or not flat:
        return f'<p class="err">{share_page.escape(T[lang]["empty"])}</p>'
    lo, hi = min(flat), max(flat)
    ys, xs = h["ys"], h["xs"]
    cw, ch = 220 / max(1, len(xs)), min(12.0, 100 / max(1, len(ys)))
    inner = ""
    for i, y in enumerate(ys):
        inner += f'<text class="lb" x="2" y="{_f(10 + i * ch + ch / 2)}">{share_page.escape(str(y)[:14])}</text>'
        for j, v in enumerate(h["values"][i]):
            if isinstance(v, (int, float)):
                op = 0.1 + 0.9 * ((v - lo) / ((hi - lo) or 1))
                inner += f'<rect x="{_f(72 + j * cw)}" y="{_f(6 + i * ch)}" width="{_f(max(cw - 0.5, 0.5))}" height="{_f(max(ch - 0.5, 0.5))}" fill="{colors[0]}" fill-opacity="{op:.2f}"/>'
    return _svg(inner, p.get("title") or "", int(min(120, 10 + len(ys) * ch + 6)))


def _funnel(p: dict[str, Any], lang: str, colors: list[str]) -> str:
    steps = p.get("steps") or []
    if not steps:
        return f'<p class="err">{share_page.escape(T[lang]["empty"])}</p>'
    top = max(s["value"] for s in steps) or 1
    inner = ""
    bh = min(18.0, 110 / len(steps) - 3)
    for i, s_ in enumerate(steps):
        w = max(3.0, 200 * s_["value"] / top)
        y = 4 + i * (bh + 3)
        inner += f'<rect x="{_f(100 - w / 2 + 50)}" y="{_f(y)}" width="{_f(w)}" height="{_f(bh)}" fill="{colors[0]}" fill-opacity="{1 - i * 0.6 / len(steps):.2f}"/>'
        inner += f'<text class="lb" x="2" y="{_f(y + bh * 0.7)}">{share_page.escape(s_["label"][:18])}: {share_page.escape(_fmt(s_["value"], lang))}</text>'
    return _svg(inner, p.get("title") or "")


def _gauge(p: dict[str, Any], lang: str, colors: list[str]) -> str:
    lo, hi = p.get("min", 0), p.get("max", 100)
    v = p.get("value") if isinstance(p.get("value"), (int, float)) else lo
    frac = 0.0 if hi == lo else max(0.0, min(1.0, (v - lo) / (hi - lo)))
    arc = 3.14159 * 70
    tone = p.get("tone")
    col = themes.TONE_COLORS.get(tone, colors[0]) if tone else colors[0]
    inner = (
        f'<path d="M20,100A70,70 0 0 1 160,100" fill="none" stroke="#e4e4e7" stroke-width="14"/>'
        f'<path d="M20,100A70,70 0 0 1 160,100" fill="none" stroke="{col}" stroke-width="14" stroke-dasharray="{arc * frac:.1f} {arc:.1f}"/>'
        f'<text x="90" y="92" text-anchor="middle" font-size="20" fill="currentColor">{share_page.escape(_fmt(v, lang))}</text>'
    )
    return f'<svg viewBox="0 0 180 110" role="img" aria-label="{share_page.escape(p.get("title") or "")}">{inner}</svg>'


def _map(p: dict[str, Any], lang: str, colors: list[str]) -> str:
    try:
        gm = geo.load(p.get("map_region") or "world")
    except (KeyError, OSError):
        return f'<p class="err">{share_page.escape(T[lang]["empty"])}</p>'
    vals = {r["id"]: r["value"] for r in p.get("regions") or []}
    top = max([abs(v) for v in vals.values()] or [1]) or 1
    w, h = gm["viewBox"][2], gm["viewBox"][3]
    inner = ""
    for f in gm["features"]:
        v = vals.get(f["id"])
        fill = colors[0] if v is not None else "#e4e4e7"
        op = 0.15 + 0.85 * abs(v) / top if v is not None else 1
        inner += f'<path d="{f["d"]}" fill="{fill}" fill-opacity="{op:.2f}" stroke="#fff" stroke-width="0.4"><title>{share_page.escape(f["name"])}{": " + share_page.escape(_fmt(v, lang)) if v is not None else ""}</title></path>'
    return f'<svg viewBox="0 0 {w} {h}" role="img" aria-label="{share_page.escape(p.get("title") or "")}">{inner}</svg>'


def _panel(p: dict[str, Any], lang: str, colors: list[str] | None = None) -> str:
    colors = colors or themes.colors(None)
    t = T[lang]
    width = int(p.get("width") or 6)
    mob = p.get("mobile") or {}
    extra = (" mh" if mob.get("hide") else "") + (f" o{int(mob['order'])}" if mob.get("order") else "")
    title = f"<h2>{share_page.escape(p.get('title') or '')}</h2>" if p.get("title") else ""
    if p.get("failed"):
        inner = f'<p class="err">{share_page.escape(t["failed"])}</p>'
    elif p["kind"] == "text":
        inner = f'<div class="txt">{share_page.escape(p.get("text") or "")}</div>'
    elif p["kind"] == "kpi":
        tone = p.get("tone")
        cls = f" tone-{tone}" if tone in themes.TONE_COLORS else ""
        inner = f'<div class="kpi{cls}">{share_page.escape(_fmt(p.get("value"), lang))}</div>'
    elif p["kind"] == "gauge":
        inner = _gauge(p, lang, colors)
    elif p["kind"] == "pie":
        inner = _pie(p, lang, colors)
    elif p["kind"] == "bar" and not p.get("point_tones"):
        inner = _bars(p, lang)
    elif p["kind"] in ("bar", "line", "area", "stacked_bar", "stacked_area", "combo"):
        inner = _lines(p, lang, colors)
    elif p["kind"] == "scatter":
        inner = _scatter(p, lang, colors)
    elif p["kind"] in ("heatmap", "retention"):
        inner = _heat(p, lang, colors)
    elif p["kind"] == "funnel":
        inner = _funnel(p, lang, colors)
    elif p["kind"] == "map":
        inner = _map(p, lang, colors)
    else:
        inner = _table(p, lang)
    if p.get("stale"):
        inner += f'<span class="stale">{share_page.escape(t["stale"])}</span>'
    return f'<section class="card w{width}{extra}">{title}{inner}</section>'


def _filter_text(value: Any, lang: str) -> str:
    t = T[lang]
    if isinstance(value, dict):
        if "last_days" in value:
            return t["last"].format(n=value["last_days"])
        return f"{value.get('from', '…')} {t['to']} {value.get('to', '…')}"
    return ", ".join(str(v) for v in value)


def render_gone(lang: str) -> str:
    t = T[lang]
    return (
        f'<!doctype html><html lang="{lang}"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        '<meta name="robots" content="noindex,nofollow,noarchive">'
        f"<title>{share_page.escape(t['gone_t'])}</title><style>{CSS}</style></head><body>"
        f'<div class="gone"><h1>{share_page.escape(t["gone_t"])}</h1><p class="sub">{share_page.escape(t["gone_p"])}</p></div>'
        "</body></html>"
    )


def render_page(payload: dict[str, Any], *, lang: str, shared_on: str) -> str:
    t = T[lang]
    title = str(payload.get("title") or "Dashboard")
    desc = payload.get("description")
    chips = "".join(
        f'<span class="chip">{share_page.escape(f["label"])}: {share_page.escape(_filter_text(f["value"], lang))}</span>'
        for f in payload.get("filters", [])
    )
    colors = themes.colors(payload.get("theme"))
    panels = "".join(_panel(p, lang, colors) for p in payload.get("panels", []))
    return (
        f'<!doctype html><html lang="{lang}"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        '<meta name="robots" content="noindex,nofollow,noarchive"><meta name="referrer" content="no-referrer">'
        f"<title>{share_page.escape(title)}</title><style>{CSS}</style></head><body><main>"
        f"<h1>{share_page.escape(title)}</h1>"
        f'<p class="sub">{share_page.escape(desc) if desc else ""} {share_page.escape(t["shared"].format(when=shared_on))}</p>'
        f'{f"<div class=chips>{chips}</div>" if chips else ""}'
        f'<div class="grid">{panels}</div>'
        f'<footer>{share_page.escape(t["foot"])}</footer></main></body></html>'
    )
