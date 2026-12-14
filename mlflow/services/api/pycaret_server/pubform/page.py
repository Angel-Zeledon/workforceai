"""The public form page: one self-contained HTML document, no scripts.

The form is a plain HTML ``<form method="post">`` to its own URL; the server
answers with the same page plus the result. The policy forbids scripts, frames,
and any request but this origin. Every value is escaped and cleaned.
"""

from __future__ import annotations

import base64
import hashlib
from html import escape as _escape
from typing import Any

from pycaret_server.agency import html as brand_html
from pycaret_server.agency.core import Brand
from pycaret_server.pubform.schema import LONGTEXT_MAX, TEXT_MAX, clean_text

LANGS = ("en", "es")
REPORT_ADDRESS = "sales@mlflow.es"

CSS = """
:root{color-scheme:light dark;--bg:#f7f7f8;--card:#fff;--line:#e4e4e7;--ink:#18181b;--mute:#52525b;--acc:#2563eb;--accsoft:#eff6ff;--up:#047857;--down:#b45309;--err:#b91c1c}
@media (prefers-color-scheme:dark){:root{--bg:#09090b;--card:#18181b;--line:#3f3f46;--ink:#fafafa;--mute:#a1a1aa;--acc:#60a5fa;--accsoft:#172554;--up:#34d399;--down:#fbbf24;--err:#f87171}}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);font:16px/1.5 "Geist Variable",system-ui,-apple-system,"Segoe UI",sans-serif}
main{max-width:560px;margin:0 auto;padding:20px 16px 48px}
.lang{display:flex;justify-content:flex-end;gap:4px;font-size:13px;margin-bottom:8px}
.lang a{color:var(--mute);text-decoration:none;padding:2px 6px;border-radius:6px}
.lang a[aria-current]{color:var(--ink);font-weight:600}
.logo{display:block;max-height:64px;max-width:200px;margin:0 0 12px}
h1{font-size:24px;line-height:1.2;margin:0 0 6px;overflow-wrap:anywhere}
h2{font-size:16px;margin:0 0 8px}
.desc{color:var(--mute);margin:0 0 18px;overflow-wrap:anywhere}
form,.result,.notice{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:16px;margin-bottom:16px}
.field{margin-bottom:14px}
label{display:block;font-weight:600;font-size:14px;margin-bottom:4px}
.help{display:block;color:var(--mute);font-size:13px;margin-top:3px}
input,select{width:100%;font:inherit;font-size:16px;padding:10px 12px;border-radius:10px;border:1px solid var(--line);background:var(--bg);color:var(--ink);min-height:44px}
input:focus,select:focus,button:focus-visible{outline:2px solid var(--acc);outline-offset:1px}
.err{color:var(--err);font-size:13px;margin-top:3px}
.bad input,.bad select{border-color:var(--err)}
button{width:100%;font:inherit;font-weight:600;font-size:16px;min-height:48px;border:0;border-radius:12px;background:var(--acc);color:#fff;cursor:pointer}
@media (prefers-color-scheme:dark){button{color:#09090b}}
.result{border-color:var(--acc)}
.big{font-size:26px;font-weight:700;overflow-wrap:anywhere;margin:2px 0}
.sub{color:var(--mute);font-size:14px;margin:0 0 8px}
.decision{display:inline-block;background:var(--accsoft);color:var(--acc);font-weight:600;border-radius:999px;padding:3px 12px;margin:4px 0 8px}
ul.why{list-style:none;margin:8px 0 0;padding:0}
ul.why li{padding:8px 0;border-top:1px solid var(--line);font-size:14px}
.up{color:var(--up);font-weight:600}.down{color:var(--down);font-weight:600}
progress{display:block;width:100%;height:6px;margin-top:4px;accent-color:var(--acc)}
.notice{border-color:var(--err);color:var(--err)}
footer{text-align:center;color:var(--mute);font-size:13px;margin-top:24px}
footer a{color:var(--mute)}
.gone{max-width:420px;margin:18vh auto;text-align:center;padding:0 16px}
"""
CSS_HASH = "sha256-" + base64.b64encode(hashlib.sha256(CSS.encode()).digest()).decode()

CSP = (
    "default-src 'none'; img-src 'self'; "
    f"style-src '{CSS_HASH}'; base-uri 'none'; form-action 'self'; "
    "frame-ancestors 'none'"
)

T: dict[str, dict[str, str]] = {
    "en": {
        "predict": "Predict",
        "choose": "Choose...",
        "yes": "Yes",
        "no": "No",
        "prepared": "Prepared by {agency}",
        "made": "Made with mymlflow",
        "report": "Report this form",
        "result": "Result",
        "predicts": "The model predicts",
        "estimate": "The estimated value is",
        "sure": "It is about {pct}% sure.",
        "decision_note": "Chance {pct}% against a limit of {thr}%.",
        "why": "What pushed this result",
        "why_class_up": "raised the chance of this answer",
        "why_class_down": "lowered the chance of this answer",
        "why_num_up": "pushed the estimate up",
        "why_num_down": "pushed the estimate down",
        "why_note": "Compared with a typical value for each question.",
        "gone_t": "This form is not available",
        "gone_p": "It may have been turned off or replaced with a new link.",
        "e_required": "This answer is needed.",
        "e_number": "Enter a number.",
        "e_integer": "Enter a whole number.",
        "e_range": "This value is outside the allowed range.",
        "e_choice": "Choose one of the options.",
        "e_date": "Enter a valid date.",
        "e_too_long": "This answer is too long.",
        "e_unknown": "This answer is not part of the form.",
        "n_invalid": "Some answers need your attention.",
        "n_rate": "Too many tries. Wait a minute and try again.",
        "n_cap": "This form has reached its monthly limit. Please try again later.",
        "n_fail": "The prediction could not be made with these answers.",
        "n_off": "This form is temporarily unavailable.",
        "n_big": "The request was too large.",
        "title_default": "Prediction form",
    },
    "es": {
        "predict": "Predecir",
        "choose": "Elige...",
        "yes": "Sí",
        "no": "No",
        "prepared": "Preparado por {agency}",
        "made": "Hecho con mymlflow",
        "report": "Denunciar este formulario",
        "result": "Resultado",
        "predicts": "El modelo predice",
        "estimate": "El valor estimado es",
        "sure": "Está seguro en un {pct} % aproximadamente.",
        "decision_note": "Probabilidad del {pct} % frente a un límite del {thr} %.",
        "why": "Qué empujó este resultado",
        "why_class_up": "aumentó la probabilidad de esta respuesta",
        "why_class_down": "redujo la probabilidad de esta respuesta",
        "why_num_up": "subió la estimación",
        "why_num_down": "bajó la estimación",
        "why_note": "Comparado con un valor típico de cada pregunta.",
        "gone_t": "Este formulario no está disponible",
        "gone_p": "Puede que se haya desactivado o cambiado por un enlace nuevo.",
        "e_required": "Falta esta respuesta.",
        "e_number": "Escribe un número.",
        "e_integer": "Escribe un número entero.",
        "e_range": "Este valor queda fuera del rango permitido.",
        "e_choice": "Elige una de las opciones.",
        "e_date": "Escribe una fecha válida.",
        "e_too_long": "Esta respuesta es demasiado larga.",
        "e_unknown": "Esta respuesta no forma parte del formulario.",
        "n_invalid": "Algunas respuestas necesitan tu atención.",
        "n_rate": "Demasiados intentos. Espera un minuto y vuelve a probar.",
        "n_cap": "Este formulario ha llegado a su límite mensual. Inténtalo más tarde.",
        "n_fail": "No se pudo hacer la predicción con estas respuestas.",
        "n_off": "Este formulario no está disponible de momento.",
        "n_big": "La petición era demasiado grande.",
        "title_default": "Formulario de predicción",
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
    for part in (accept or "").split(","):
        code = part.split(";")[0].strip().lower()[:2]
        if code in LANGS:
            return code
    return "en"


def esc(value: Any, limit: int = 400) -> str:
    return _escape(clean_text(value, limit))


def fmt_number(v: float, lang: str) -> str:
    if float(v).is_integer() and abs(v) < 1e15:
        text = f"{int(v):,}"
    else:
        text = f"{v:,.2f}" if abs(v) >= 1 else f"{v:.4g}"
    if lang == "es":
        text = text.replace(",", "\x00").replace(".", ",").replace("\x00", ".")
    return text


def _pct(p: float, lang: str) -> str:
    return fmt_number(round(p * 100, 1), lang)


def show_value(v: Any, kind: str, lang: str) -> str:
    t = T[lang]
    if v is None:
        return ""
    if kind == "yesno":
        return t["yes"] if v else t["no"]
    if isinstance(v, bool):
        return t["yes"] if v else t["no"]
    if isinstance(v, (int, float)):
        return fmt_number(float(v), lang)
    return esc(v, 100)


def _input(f: dict[str, Any], raw: str, lang: str, bad: bool) -> str:
    t = T[lang]
    name = esc(f["key"])
    fid = f"in-{name}"
    kind = f["kind"]
    req = " required" if kind != "text" else ""
    ids = (["h-" + name] if f.get("help") else []) + (["e-" + name] if bad else [])
    describedby = f' aria-describedby="{" ".join(ids)}"' if ids else ""
    inv = ' aria-invalid="true"' if bad else ""
    val = esc(raw, 200)
    if kind == "number":
        step = "1" if f.get("integer") else "any"
        return (
            f'<input id="{fid}" name="{name}" type="number" step="{step}" '
            f'inputmode="{"numeric" if f.get("integer") else "decimal"}" '
            f'value="{val}"{req}{inv}{describedby}>'
        )
    if kind == "date":
        return (
            f'<input id="{fid}" name="{name}" type="date" min="1900-01-01" max="2100-12-31" '
            f'value="{val}"{req}{inv}{describedby}>'
        )
    if kind in ("choice", "yesno"):
        if kind == "yesno":
            opts = [("true", t["yes"]), ("false", t["no"])]
        else:
            opts = [(str(o), str(o)) for o in f["options"]]
        body = f'<option value="">{esc(t["choose"])}</option>' + "".join(
            f'<option value="{esc(v)}"{" selected" if str(raw) == v else ""}>{esc(label)}</option>'
            for v, label in opts
        )
        return f'<select id="{fid}" name="{name}"{req}{inv}{describedby}>{body}</select>'
    if kind == "longtext":
        return (
            f'<textarea id="{fid}" name="{name}" rows="6" maxlength="{LONGTEXT_MAX}" '
            f"required{inv}{describedby}>{esc(raw, LONGTEXT_MAX)}</textarea>"
        )
    return (
        f'<input id="{fid}" name="{name}" type="text" maxlength="{TEXT_MAX}" '
        f'value="{val}"{inv}{describedby}>'
    )


def _result(result: dict[str, Any], meta: dict[str, Any], lang: str) -> str:
    t = T[lang]
    classification = meta.get("task") == "classification"
    pred = result["prediction"]
    shown = (
        fmt_number(float(pred), lang)
        if isinstance(pred, (int, float)) and not isinstance(pred, bool) and not classification
        else esc(pred, 100)
    )
    parts = [
        '<section class="result" role="status" aria-live="polite" id="result">',
        f"<h2>{esc(t['result'])}</h2>",
        f'<p class="sub">{esc(t["predicts"] if classification else t["estimate"])}</p>',
        f'<p class="big">{shown}</p>',
    ]
    if result.get("confidence") is not None:
        parts.append(f'<p class="sub">{esc(t["sure"].format(pct=_pct(result["confidence"], lang)))}</p>')
    d = result.get("decision")
    if d:
        note = t["decision_note"].format(pct=_pct(d["probability"], lang), thr=_pct(d["threshold"], lang))
        parts.append(f'<p class="decision">{esc(d["text"], 60)}</p><p class="sub">{esc(note)}</p>')
    reasons = result.get("reasons") or []
    if reasons:
        parts.append(f"<h2>{esc(t['why'])}</h2>")
        parts.append(f'<p class="sub">{esc(t["why_note"])}</p><ul class="why">')
        for r in reasons:
            up = r["direction"] == "up"
            word = t[("why_class_" if classification else "why_num_") + ("up" if up else "down")]
            arrow = "↑" if up else "↓"
            parts.append(
                f'<li><span class="{"up" if up else "down"}">{arrow} '
                f"{esc(r['label'], 80)}: {show_value(r['value'], r['kind'], lang)}</span> "
                f"- {esc(word)}"
                f'<progress max="1" value="{float(r["strength"]):.3f}"></progress></li>'
            )
        parts.append("</ul>")
    parts.append("</section>")
    return "".join(parts)


def render_page(
    form: dict[str, Any],
    *,
    lang: str,
    token: str,
    base_url: str,
    values: dict[str, str] | None = None,
    errors: dict[str, str] | None = None,
    result: dict[str, Any] | None = None,
    notice: str | None = None,
    brand: Brand | None = None,
) -> str:
    """The whole page. ``form``: title, description, has_logo, fields (public view), meta.

    ``brand`` (agency mode) gives the page the client's accent colour and, when the form has
    no logo of its own, the client's logo; the footer then names the agency instead of the product.
    """
    t = T[lang]
    values = values or {}
    errors = errors or {}
    title = esc(form["title"], 120) or esc(t["title_default"])
    cur = ' aria-current="true"'
    langs = "".join(f'<a href="?lang={c}"{cur if c == lang else ""}>{c.upper()}</a>' for c in LANGS)
    parts = [
        f'<!doctype html><html lang="{lang}"><head><meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width,initial-scale=1">',
        '<meta name="robots" content="noindex,nofollow,noarchive">',
        '<meta name="referrer" content="no-referrer">',
        f"<title>{title}</title><style>{style_of(brand)}</style></head><body><main>",
        f'<nav class="lang" aria-label="Language">{langs}</nav>',
    ]
    if form.get("has_logo"):
        version = esc(form.get("logo_version") or "", 40)
        parts.append(f'<img class="logo" src="/f/{esc(token, 200)}/logo?v={version}" alt="">')
    elif brand is not None and brand.logo_version:
        parts.append(
            f'<img class="logo" src="/f/{esc(token, 200)}/brand/logo?v={esc(brand.logo_version, 40)}" alt="">'
        )
    parts.append(f"<h1>{title}</h1>")
    if form.get("description"):
        parts.append(f'<p class="desc">{esc(form["description"], 500)}</p>')
    if notice:
        parts.append(f'<p class="notice" role="alert">{esc(t[notice])}</p>')
    if result is not None:
        parts.append(_result(result, form.get("meta") or {}, lang))
    parts.append(f'<form method="post" action="?lang={lang}" autocomplete="off" novalidate>')
    for f in form["fields"]:
        key = f["key"]
        bad = key in errors
        parts.append(f'<div class="field{" bad" if bad else ""}">')
        parts.append(f'<label for="in-{esc(key)}">{esc(f["label"], 80)}</label>')
        parts.append(_input(f, values.get(key, ""), lang, bad))
        if f.get("help"):
            parts.append(f'<span class="help" id="h-{esc(key)}">{esc(f["help"], 200)}</span>')
        if bad:
            parts.append(f'<div class="err" id="e-{esc(key)}">{esc(t["e_" + errors[key]])}</div>')
        parts.append("</div>")
    parts.append(f'<button type="submit">{esc(t["predict"])}</button></form>')
    # The report link names the form by its id, never by its secret link.
    report = esc(f"mailto:{REPORT_ADDRESS}?subject=Report form {form.get('id', '')}", 200).replace(" ", "%20")
    if brand is not None:
        who = (
            esc(t["prepared"].format(agency=brand.agency_name or ""), 120)
            if brand.prepared_by and brand.agency_name
            else esc(brand.client_name, 120)
        )
        parts.append(f'<footer>{who} &middot; <a href="{report}">{esc(t["report"])}</a></footer>')
    else:
        parts.append(
            f'<footer><a href="{esc(base_url, 200)}" rel="noopener noreferrer">{esc(t["made"])}</a>'
            f' &middot; <a href="{report}">{esc(t["report"])}</a></footer>'
        )
    parts.append("</main></body></html>")
    return "".join(parts)


def render_gone(lang: str) -> str:
    t = T[lang]
    return (
        f'<!doctype html><html lang="{lang}"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        '<meta name="robots" content="noindex,nofollow,noarchive">'
        f"<title>{esc(t['gone_t'])}</title><style>{CSS}</style></head><body>"
        f'<div class="gone"><h1>{esc(t["gone_t"])}</h1><p class="desc">{esc(t["gone_p"])}</p></div>'
        "</body></html>"
    )
