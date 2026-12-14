"""The public page of a share: one self-contained HTML document, no scripts.

Server-rendered on purpose: link previews (open graph) are read by crawlers
that run no JavaScript, the strict policy can forbid scripts altogether, and
the page needs no token handling in the browser. Every value is escaped; the
only inline code is one constant stylesheet, allowed by its hash.
"""

from __future__ import annotations

import base64
import hashlib
from html import escape as _escape
from typing import Any

from pycaret_server.agency import html as brand_html
from pycaret_server.agency.core import Brand
from pycaret_server.sharing.snapshot import clean_text

LANGS = ("en", "es")


def escape(value: Any) -> str:
    """HTML-escape ``value`` after removing bidi, zero-width and control characters."""
    text = clean_text(value, 400) if isinstance(value, str) else clean_text(str(value), 400)
    return _escape(text or "")

CSS = """
:root{color-scheme:light dark;--bg:#f7f7f8;--card:#fff;--line:#ececef;--ink:#18181b;--mute:#52525b;--acc:#2563eb;--accsoft:#eff6ff;--best:#ecfdf5}
@media (prefers-color-scheme:dark){:root{--bg:#09090b;--card:#18181b;--line:#27272a;--ink:#fafafa;--mute:#a1a1aa;--acc:#60a5fa;--accsoft:#172554;--best:#052e16}}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);font:15px/1.5 "Geist Variable",system-ui,-apple-system,"Segoe UI",sans-serif}
main{max-width:960px;margin:0 auto;padding:20px 16px 56px}
header.top{display:flex;align-items:center;justify-content:space-between;gap:12px;margin-bottom:20px;font-size:13px;color:var(--mute)}
.brand{font-weight:700;color:var(--ink);text-decoration:none;font-size:16px}
.lang a{color:var(--mute);text-decoration:none;padding:2px 6px;border-radius:6px}
.lang a[aria-current]{color:var(--ink);font-weight:600}
h1{font-size:26px;line-height:1.2;margin:0 0 4px;overflow-wrap:anywhere}
h2{font-size:15px;margin:28px 0 10px;letter-spacing:.01em}
.sub{color:var(--mute);margin:0 0 18px;font-size:14px}
.badge{display:inline-block;font-size:12px;padding:2px 8px;border-radius:999px;background:var(--accsoft);color:var(--acc);margin-right:6px}
.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:10px}
.card{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:12px 14px}
.card .k{font-size:12px;color:var(--mute)}
.card .v{font-size:19px;font-weight:600;overflow-wrap:anywhere}
ol.steps{list-style:none;margin:0;padding:0;display:flex;flex-wrap:wrap;gap:8px}
ol.steps li{background:var(--card);border:1px solid var(--line);border-radius:999px;padding:4px 12px;font-size:13px}
.scroll{overflow-x:auto;border:1px solid var(--line);border-radius:12px;background:var(--card)}
table{border-collapse:collapse;width:100%;font-size:13px}
th,td{padding:8px 12px;text-align:right;white-space:nowrap;border-bottom:1px solid var(--line)}
th:nth-child(-n+3),td:nth-child(-n+3){text-align:left}
tr:last-child td{border-bottom:0}
tr.best td{background:var(--best);font-weight:600}
th{color:var(--mute);font-weight:500}
figure{margin:0 0 16px;background:#fff;border:1px solid var(--line);border-radius:12px;overflow:hidden}
figure img{display:block;width:100%;height:auto}
figcaption{padding:8px 12px;font-size:13px;color:#52525b;background:#fafafa;border-top:1px solid #ececef}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,420px),1fr));gap:12px}
.cta{margin-top:36px;padding:18px;border-radius:14px;background:linear-gradient(135deg,#2563eb,#06b6d4);color:#fff;display:flex;flex-wrap:wrap;gap:12px;align-items:center;justify-content:space-between}
.cta b{font-size:16px}
.cta a{background:#fff;color:#1d4ed8;text-decoration:none;font-weight:600;padding:8px 16px;border-radius:9px}
.note{color:var(--mute);font-size:12px;margin-top:14px}
.empty{color:var(--mute);font-size:14px}
.gone{max-width:420px;margin:18vh auto;text-align:center;padding:0 16px}
"""
CSS_HASH = "sha256-" + base64.b64encode(hashlib.sha256(CSS.encode()).digest()).decode()

CSP = (
    "default-src 'none'; img-src 'self' data:; "
    f"style-src '{CSS_HASH}'; base-uri 'none'; form-action 'none'; "
    "frame-ancestors 'none'"
)

T: dict[str, dict[str, str]] = {
    "en": {
        "title": "{name} - shared on mymlflow",
        "readonly": "Shared snapshot, read-only",
        "shared": "Shared {date}",
        "expires": "Link valid until {date}",
        "rows": "Rows",
        "columns": "Columns",
        "target": "Predicts",
        "dataset": "Dataset",
        "steps": "How the data was prepared",
        "nosteps": "No preparation steps.",
        "ranking": "Models ranked",
        "model": "Model",
        "recipe": "Recipe",
        "rank": "#",
        "best": "Best",
        "baseline": "Reference",
        "charts": "Charts",
        "chart_of": "{chart} - {model}",
        "nocharts": "No charts in this snapshot.",
        "preparing": "The charts are being prepared. Reload this page in a minute.",
        "failed": "The charts could not be prepared; the ranking above is complete.",
        "prepared": "Prepared by {agency}",
        "made": "Made with mymlflow",
        "madesub": "Build, compare and ship machine-learning models without being a data scientist.",
        "signup": "Create your free account",
        "note": "A frozen snapshot: it shows results at the time it was shared and never reads the data again.",
        "gone_t": "This link is not available",
        "gone_p": "It may have expired, been turned off, or never existed.",
        "desc": "{task} pipeline on {rows} rows. Best model: {best}.",
        "desc_short": "{task} pipeline. Best model: {best}.",
        "tasks": "classification:Classification|regression:Regression|clustering:Clustering|anomaly:Anomaly detection|time_series:Forecasting",
        "kinds": "compare:Compared|tuned:Tuned|ensembled:Ensemble|blended:Blend|stacked:Stack|manual:Manual|calibrated:Calibrated",
        "plots": "confusion_matrix:Confusion matrix|roc_curve:ROC curve|feature_importance:What matters most|prediction_error:Predicted vs real|residuals:Residuals|cluster_distribution:Group sizes|embedding_2d:Groups in 2D|pr_curve:Precision and recall|calibration_curve:Calibration|learning_curve:Learning curve|ranking_bars:Models compared",
    },
    "es": {
        "title": "{name} - compartido en mymlflow",
        "readonly": "Copia compartida, solo lectura",
        "shared": "Compartido el {date}",
        "expires": "Enlace válido hasta el {date}",
        "rows": "Filas",
        "columns": "Columnas",
        "target": "Predice",
        "dataset": "Datos",
        "steps": "Cómo se prepararon los datos",
        "nosteps": "Sin pasos de preparación.",
        "ranking": "Modelos ordenados",
        "model": "Modelo",
        "recipe": "Receta",
        "rank": "#",
        "best": "Mejor",
        "baseline": "Referencia",
        "charts": "Gráficos",
        "chart_of": "{chart} - {model}",
        "nocharts": "Esta copia no incluye gráficos.",
        "preparing": "Se están preparando los gráficos. Recarga esta página en un minuto.",
        "failed": "No se pudieron preparar los gráficos; el ranking de arriba está completo.",
        "prepared": "Preparado por {agency}",
        "made": "Hecho con mymlflow",
        "madesub": "Crea, compara y publica modelos de aprendizaje automático sin ser científico de datos.",
        "signup": "Crea tu cuenta gratis",
        "note": "Una copia congelada: muestra los resultados del momento en que se compartió y no vuelve a leer los datos.",
        "gone_t": "Este enlace no está disponible",
        "gone_p": "Puede haber caducado, haberse desactivado o no existir.",
        "desc": "Pipeline de {task} sobre {rows} filas. Mejor modelo: {best}.",
        "desc_short": "Pipeline de {task}. Mejor modelo: {best}.",
        "tasks": "classification:Clasificación|regression:Regresión|clustering:Agrupación|anomaly:Detección de anomalías|time_series:Pronóstico",
        "kinds": "compare:Comparado|tuned:Ajustado|ensembled:Conjunto|blended:Mezcla|stacked:Apilado|manual:Manual|calibrated:Calibrado",
        "plots": "confusion_matrix:Matriz de confusión|roc_curve:Curva ROC|feature_importance:Qué pesa más|prediction_error:Predicho vs real|residuals:Residuos|cluster_distribution:Tamaño de los grupos|embedding_2d:Grupos en 2D|pr_curve:Precisión y exhaustividad|calibration_curve:Calibración|learning_curve:Curva de aprendizaje|ranking_bars:Modelos comparados",
    },
}


def style_of(brand: Brand | None) -> str:
    """The stylesheet text a page serves (the constant one, plus a brand override when branded)."""
    return CSS if brand is None else CSS + brand_html.css_extra(brand.color)


def csp_of(brand: Brand | None) -> str:
    """The content policy that allows exactly :func:`style_of`."""
    return CSP if brand is None else brand_html.csp_for(CSP, CSS_HASH, style_of(brand))


def pick_lang(query: str | None, accept: str | None) -> str:
    if query in LANGS:
        return str(query)
    first = (accept or "").split(",")[0].strip().lower()
    return "es" if first.startswith("es") else "en"


def _map(lang: str, key: str) -> dict[str, str]:
    return dict(p.split(":", 1) for p in T[lang][key].split("|"))


def _num(v: float) -> str:
    return f"{v:.4f}".rstrip("0").rstrip(".") if abs(v) < 1000 else f"{v:,.0f}"


def _int(v: int | None, lang: str) -> str:
    return "-" if v is None else f"{v:,}".replace(",", "." if lang == "es" else ",")


def best_model(payload: dict[str, Any]) -> str:
    for m in payload.get("ranking", []):
        if m.get("is_best"):
            return str(m["model"])
    ranked = [m for m in payload.get("ranking", []) if not m.get("is_baseline")]
    return str(ranked[0]["model"]) if ranked else "-"


def render_description(payload: dict[str, Any], lang: str) -> str:
    t = T[lang]
    task = _map(lang, "tasks").get(payload.get("task", ""), "ML")
    rows = (payload.get("dataset") or {}).get("rows")
    best = best_model(payload)
    if rows:
        return t["desc"].format(task=task, rows=_int(rows, lang), best=best)
    return t["desc_short"].format(task=task, best=best)


def render_gone(lang: str) -> str:
    t = T[lang]
    return (
        f'<!doctype html><html lang="{lang}"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        '<meta name="robots" content="noindex,nofollow,noarchive">'
        f"<title>{escape(t['gone_t'])}</title><style>{CSS}</style></head><body>"
        f'<div class="gone"><h1>{escape(t["gone_t"])}</h1><p class="sub">{escape(t["gone_p"])}</p></div>'
        "</body></html>"
    )


def render_page(
    payload: dict[str, Any],
    *,
    lang: str,
    token: str,
    shared_on: str,
    expires_on: str | None,
    signup_url: str,
    base_url: str,
    n_images: int,
    status: str = "ready",
    brand: Brand | None = None,
    logo_url: str | None = None,
    agency_logo_url: str | None = None,
    base_path: str | None = None,
    actions_html: str = "",
) -> str:
    """The full document for a share (``token`` is only used to build image URLs).

    ``brand`` (agency mode) swaps the product's name, accent colour and call to action
    for the client's logo, colour and an optional "Prepared by" line. The stylesheet
    then differs from :data:`CSS`: use :func:`style_of` for the matching policy.
    """
    t = T[lang]
    tasks, kinds, plots = _map(lang, "tasks"), _map(lang, "kinds"), _map(lang, "plots")
    ds = payload.get("dataset") or {}
    name = str(payload.get("pipeline_name") or "Pipeline")
    title = t["title"].format(name=name)
    desc = render_description(payload, lang)
    path = base_path or f"/s/{token}"
    portal = status == "portal"  # a client page: live ranking, no charts, no snapshot note
    charts = [c for c in payload.get("charts", []) if 0 <= int(c["position"]) < n_images]
    ranking = payload.get("ranking", [])

    og_img = f"{base_url}{path}/chart/{charts[0]['position']}.png" if charts else f"{base_url}/brand/favicon-512.png"
    head = [
        '<meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width,initial-scale=1">',
        '<meta name="robots" content="noindex,nofollow,noarchive">',
        '<meta name="referrer" content="no-referrer">',
        f"<title>{escape(title)}</title>",
        f'<meta name="description" content="{escape(desc)}">',
        '<meta property="og:type" content="website">',
        f'<meta property="og:site_name" content="{escape(brand.client_name if brand else "mymlflow")}">',
        f'<meta property="og:title" content="{escape(title)}">',
        f'<meta property="og:description" content="{escape(desc)}">',
        f'<meta property="og:image" content="{escape(og_img)}">',
        f'<meta name="twitter:card" content="{"summary_large_image" if charts else "summary"}">',
        f'<meta name="twitter:title" content="{escape(title)}">',
        f'<meta name="twitter:description" content="{escape(desc)}">',
        f'<meta name="twitter:image" content="{escape(og_img)}">',
        f'<link rel="icon" href="{escape(base_url)}/brand/favicon-32.png">',
        f"<style>{style_of(brand)}</style>",
    ]

    cards = [(t["rows"], _int(ds.get("rows"), lang)), (t["columns"], _int(ds.get("columns"), lang))]
    if ds.get("target"):
        cards.append((t["target"], str(ds["target"])))
    if ds.get("name"):
        cards.append((t["dataset"], str(ds["name"])))
    cards_html = "".join(
        f'<div class="card"><div class="k">{escape(k)}</div><div class="v">{escape(v)}</div></div>'
        for k, v in cards
    )

    steps = payload.get("steps") or []
    steps_html = (
        '<ol class="steps">' + "".join(f"<li>{escape(str(s))}</li>" for s in steps) + "</ol>"
        if steps
        else f'<p class="empty">{escape(t["nosteps"])}</p>'
    )

    metric_names = payload.get("metric_names") or []
    head_cells = "".join(
        f"<th>{escape(h)}</th>"
        for h in [t["rank"], t["model"], t["recipe"], *metric_names]
    )
    body_rows = []
    for m in ranking:
        flag = ""
        if m.get("is_best"):
            flag = f' <span class="badge">{escape(t["best"])}</span>'
        elif m.get("is_baseline"):
            flag = f' <span class="badge">{escape(t["baseline"])}</span>'
        recipe = m.get("recipe") or ""
        kind = kinds.get(m.get("kind", ""), "")
        cells = [
            escape("-" if m.get("rank") is None else str(m["rank"])),
            escape(str(m["model"])) + flag,
            escape(" - ".join(x for x in (recipe, kind if m.get("kind") != "compare" else "") if x)),
            *[
                escape(_num(m["metrics"][k])) if k in m.get("metrics", {}) else "-"
                for k in metric_names
            ],
        ]
        cls = ' class="best"' if m.get("is_best") else ""
        body_rows.append(f"<tr{cls}>" + "".join(f"<td>{c}</td>" for c in cells) + "</tr>")
    table = (
        f'<div class="scroll"><table><thead><tr>{head_cells}</tr></thead><tbody>'
        + "".join(body_rows)
        + "</tbody></table></div>"
    )

    figs = []
    for c in charts:
        model = ranking[c["model"]]["model"] if 0 <= int(c["model"]) < len(ranking) else ""
        chart_name = plots.get(c["kind"], c["kind"])
        label = t["chart_of"].format(chart=chart_name, model=model) if model else chart_name
        figs.append(
            f'<figure><img src="{path}/chart/{int(c["position"])}.png" alt="{escape(label)}" '
            f'loading="lazy"><figcaption>{escape(label)}</figcaption></figure>'
        )
    if figs:
        charts_html = f'<div class="grid">{"".join(figs)}</div>'
    else:
        key = {"rendering": "preparing", "failed": "failed"}.get(status, "nocharts")
        charts_html = f'<p class="empty">{escape(t[key])}</p>'

    current = ' aria-current="true"'
    lang_links = " ".join(
        f'<a href="{path}?lang={code}"{current if code == lang else ""}>{code.upper()}</a>'
        for code in LANGS
    )
    expiry = f" · {escape(t['expires'].format(date=expires_on))}" if expires_on else ""
    if brand is not None:
        top = brand_html.brand_mark(brand, logo_url)
        cta = brand_html.prepared_by(
            brand, t["prepared"].format(agency=brand.agency_name or ""), agency_logo_url
        )
    else:
        top = f'<a class="brand" href="{escape(signup_url)}" rel="noopener noreferrer nofollow">mymlflow</a>'
        cta = (
            f'<section class="cta"><div><b>{escape(t["made"])}</b><div>{escape(t["madesub"])}</div></div>'
            f'<a href="{escape(signup_url)}" rel="noopener noreferrer nofollow">{escape(t["signup"])}</a></section>'
        )
    body = f"""<main>
<header class="top">{top}<span class="lang">{lang_links}</span></header>
<span class="badge">{escape(t["readonly"])}</span>
<h1>{escape(name)}</h1>
<p class="sub">{escape(tasks.get(payload.get("task", ""), ""))} · {escape(t["shared"].format(date=shared_on))}{expiry}</p>{actions_html}
<div class="cards">{cards_html}</div>
<h2>{escape(t["steps"])}</h2>{steps_html}
<h2>{escape(t["ranking"])}</h2>{table}
{"" if portal else f'<h2>{escape(t["charts"])}</h2>{charts_html}'}
{cta}
{"" if portal else f'<p class="note">{escape(t["note"])}</p>'}
</main>"""
    return f'<!doctype html><html lang="{lang}"><head>{"".join(head)}</head><body>{body}</body></html>'
