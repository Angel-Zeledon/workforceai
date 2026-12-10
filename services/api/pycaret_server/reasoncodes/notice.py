"""The printable notice of reasons for one person (HTML, English or Spanish).

Self-contained page with a print stylesheet (browser "Save as PDF"). It holds only what the
sender typed (organisation, person, reference, date, contact, extra text) and the reasons;
nothing is stored. Every value is HTML-escaped. It states no law and makes no compliance
claim: the sender adds any wording their regulator requires in ``footer_text``.
"""

from __future__ import annotations

import re
from datetime import date
from html import escape
from typing import Any

from fastapi import status

from pycaret_server.errors import ApiError

KINDS = ("denial", "hold")
_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")
LIMITS = {
    "organization": 120,
    "applicant_name": 120,
    "reference": 60,
    "contact": 300,
    "footer_text": 1200,
}

STRINGS: dict[str, dict[str, str]] = {
    "en": {
        "title": "Notice of the reasons for our decision",
        "denial": "We are not able to approve your request.",
        "hold": "We have put your operation on hold for review.",
        "to": "To",
        "ref": "Reference",
        "date": "Date",
        "reasons": "The main reasons for this decision were:",
        "none": "No specific reason could be given automatically. Please contact us.",
        "wrong": "If you think any of this information is wrong, or you want a person to review the decision, contact us:",
        "auto": "This decision was supported by an automated model. A person is available to review it on request.",
    },
    "es": {
        "title": "Aviso de los motivos de nuestra decisión",
        "denial": "No podemos aprobar su solicitud.",
        "hold": "Hemos puesto su operación en espera para revisarla.",
        "to": "Para",
        "ref": "Referencia",
        "date": "Fecha",
        "reasons": "Los principales motivos de esta decisión fueron:",
        "none": "No se pudo indicar un motivo concreto de forma automática. Por favor, contáctenos.",
        "wrong": "Si cree que alguno de estos datos es incorrecto, o quiere que una persona revise la decisión, contáctenos:",
        "auto": "Esta decisión se apoyó en un modelo automático. Una persona puede revisarla si lo solicita.",
    },
}

CSS = (
    "body{font:15px/1.5 -apple-system,Segoe UI,Roboto,Helvetica,Arial,sans-serif;color:#111;"
    "max-width:680px;margin:32px auto;padding:0 20px}"
    "h1{font-size:22px;margin:0 0 4px}.org{color:#444;margin:0 0 24px}"
    "dl{display:grid;grid-template-columns:110px 1fr;gap:4px 12px;margin:0 0 20px}"
    "dt{color:#555}dd{margin:0}ol{padding-left:22px}li{margin:6px 0}"
    "li b{font-variant-numeric:tabular-nums;margin-right:6px}"
    ".small{color:#555;font-size:13px;margin-top:24px}.foot{white-space:pre-wrap}"
    "@media print{body{margin:0}}@page{margin:18mm}"
)


def _notice_error(field: str, message: str) -> ApiError:
    return ApiError(
        status.HTTP_422_UNPROCESSABLE_CONTENT,
        "reasoncodes_notice_bad_input",
        f"the notice input {field!r} is not valid: {message}",
        field=field,
    )


def clean(field: str, value: Any) -> str:
    if value is None:
        return ""
    if not isinstance(value, str):
        raise _notice_error(field, "must be text")
    text = _CONTROL.sub(" ", value).strip()
    if len(text) > LIMITS[field]:
        raise _notice_error(field, f"at most {LIMITS[field]} characters")
    return text


def clean_date(value: Any) -> str:
    if value in (None, ""):
        return date.today().isoformat()
    try:
        return date.fromisoformat(str(value)).isoformat()
    except ValueError:
        raise _notice_error("decision_date", "use YYYY-MM-DD") from None


def render(
    *,
    language: str,
    kind: str,
    reasons: list[dict[str, Any]],
    organization: str = "",
    applicant_name: str = "",
    reference: str = "",
    decision_date: str = "",
    contact: str = "",
    footer_text: str = "",
) -> str:
    """The notice as a full HTML document. ``reasons`` are ``{code, text}`` in ``language``."""
    t = STRINGS[language]
    e = escape
    rows = []
    if applicant_name:
        rows.append(f"<dt>{e(t['to'])}</dt><dd>{e(applicant_name)}</dd>")
    if reference:
        rows.append(f"<dt>{e(t['ref'])}</dt><dd>{e(reference)}</dd>")
    if decision_date:
        rows.append(f"<dt>{e(t['date'])}</dt><dd>{e(decision_date)}</dd>")
    if reasons:
        items = "".join(f"<li><b>{e(r['code'])}</b> {e(r['text'])}</li>" for r in reasons)
        body = f"<p>{e(t['reasons'])}</p><ol>{items}</ol>"
    else:
        body = f"<p>{e(t['none'])}</p>"
    contact_html = f"<p>{e(t['wrong'])}<br>{e(contact)}</p>" if contact else ""
    foot_html = f'<p class="small foot">{e(footer_text)}</p>' if footer_text else ""
    org_html = f'<p class="org">{e(organization)}</p>' if organization else ""
    return (
        f'<!doctype html><html lang="{language}"><head><meta charset="utf-8">'
        f'<meta name="viewport" content="width=device-width,initial-scale=1">'
        f"<title>{e(t['title'])}</title><style>{CSS}</style></head><body>"
        f"<h1>{e(t['title'])}</h1>{org_html}"
        f"<dl>{''.join(rows)}</dl><p>{e(t[kind])}</p>{body}{contact_html}"
        f'<p class="small">{e(t["auto"])}</p>{foot_html}'
        "</body></html>"
    )
