"""The public page of a dashboard share: one self-contained HTML document, no scripts, every value escaped.

Bars use ``<meter>`` (no inline styles, so the strict policy that allows one constant stylesheet still holds).
"""

from __future__ import annotations

from typing import Any

from pycaret_server.agency import html as brand_html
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
"""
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
    body = "".join(
        "<tr>"
        + "".join(
            f'<td class="{"n" if kinds.get(c) == "numeric" else ""}">{share_page.escape(_fmt(v, lang))}</td>'
            for c, v in zip(cols, r, strict=False)
        )
        + "</tr>"
        for r in rows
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


def _panel(p: dict[str, Any], lang: str) -> str:
    t = T[lang]
    width = int(p.get("width") or 6)
    title = f"<h2>{share_page.escape(p.get('title') or '')}</h2>" if p.get("title") else ""
    if p.get("failed"):
        inner = f'<p class="err">{share_page.escape(t["failed"])}</p>'
    elif p["kind"] == "text":
        inner = f'<div class="txt">{share_page.escape(p.get("text") or "")}</div>'
    elif p["kind"] == "kpi":
        inner = f'<div class="kpi">{share_page.escape(_fmt(p.get("value"), lang))}</div>'
    elif p["kind"] in ("bar", "pie"):
        inner = _bars(p, lang)
    else:
        inner = _table(p, lang)
    return f'<section class="card w{width}">{title}{inner}</section>'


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
    panels = "".join(_panel(p, lang) for p in payload.get("panels", []))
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
