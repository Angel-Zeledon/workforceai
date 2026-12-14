"""A report as a mail: an HTML table (the first rows) plus the whole table as a CSV.

No template engine and no extra dependency: every cell is escaped, the CSV goes
through ``pred_schedules.output.safe_csv`` so a text cell can never run as a
spreadsheet formula. Texts are English or Spanish (the schedule's language).
"""

from __future__ import annotations

import html
import re
from datetime import UTC, datetime
from typing import Any

import pandas as pd

from pycaret_server import mailer
from pycaret_server.analyst_reports.sources import ReportContent
from pycaret_server.pred_schedules import output

LANGS = ("en", "es")

_T = {
    "en": {
        "open": "Open scheduled reports in mymlflow",
        "more": "{n} more rows are in the attached CSV.",
        "more_noattach": "{n} more rows are not shown here.",
        "too_big": "The CSV ({mb:.1f} MB) is too big to attach.",
        "empty": "No rows.",
        "truncated_input": "The data was cut at the row limit, so these numbers cover part of it.",
        "definition": "Definition: {d}",
        "alert_head": "Alert: {name}",
        "gt": "{label} is {v}, above {x}.",
        "gte": "{label} is {v}, at or above {x}.",
        "lt": "{label} is {v}, below {x}.",
        "lte": "{label} is {v}, at or below {x}.",
        "rises_pct": "{label} is {v}, up {p}% from the previous run ({prev}). Threshold: {x}%.",
        "falls_pct": "{label} is {v}, down {p}% from the previous run ({prev}). Threshold: {x}%.",
        "ranat": "Generated {when} UTC.",
        "subject_alert": "Alert: {name}",
        "sent_by": "You get this because you are on the recipient list of this report.",
        "fail_head": "A scheduled report failed",
        "fail_subject": "Report failed: {name}",
        "fail_l1": "The scheduled report '{name}' failed.",
        "fail_l2": "Reason: {reason}",
        "fail_l3": "You will not get another email until it works again.",
        "fail_l4": "It was paused so it does not keep failing. Fix it and turn it back on.",
    },
    "es": {
        "open": "Abrir informes programados en mymlflow",
        "more": "Hay {n} filas más en el CSV adjunto.",
        "more_noattach": "{n} filas más no se muestran aquí.",
        "too_big": "El CSV ({mb:.1f} MB) es demasiado grande para adjuntarlo.",
        "empty": "Sin filas.",
        "truncated_input": "Los datos se cortaron en el límite de filas, así que estas cifras cubren una parte.",
        "definition": "Definición: {d}",
        "alert_head": "Alerta: {name}",
        "gt": "{label} vale {v}, por encima de {x}.",
        "gte": "{label} vale {v}, igual o por encima de {x}.",
        "lt": "{label} vale {v}, por debajo de {x}.",
        "lte": "{label} vale {v}, igual o por debajo de {x}.",
        "rises_pct": "{label} vale {v}, un {p}% más que en la ejecución anterior ({prev}). Umbral: {x}%.",
        "falls_pct": "{label} vale {v}, un {p}% menos que en la ejecución anterior ({prev}). Umbral: {x}%.",
        "ranat": "Generado {when} UTC.",
        "subject_alert": "Alerta: {name}",
        "sent_by": "Recibes esto porque estás en la lista de destinatarios de este informe.",
        "fail_head": "Ha fallado un informe programado",
        "fail_subject": "Informe fallido: {name}",
        "fail_l1": "El informe programado '{name}' ha fallado.",
        "fail_l2": "Motivo: {reason}",
        "fail_l3": "No recibirás otro correo hasta que vuelva a funcionar.",
        "fail_l4": "Se pausó para que no siga fallando. Corrígelo y vuelve a activarlo.",
    },
}


def tr(lang: str, key: str, **kw: Any) -> str:
    return _T.get(lang, _T["en"])[key].format(**kw)


def fmt_number(v: float, lang: str = "en", unit: str | None = None, currency: str | None = None) -> str:
    """``1,234.5`` (en) / ``1.234,5`` (es); percent and money get their suffix."""
    if float(v).is_integer() and abs(v) < 1e15:
        text = f"{int(v):,}"
    else:
        text = f"{v:,.2f}"
    if lang == "es":
        text = text.replace(",", "\0").replace(".", ",").replace("\0", ".")
    if unit == "percent":
        return text + " %"
    if unit == "money" and currency:
        return f"{text} {currency}"
    return text


def _cell(v: Any, lang: str) -> str:
    if v is None:
        return ""
    if isinstance(v, bool):
        return str(v).lower()
    if isinstance(v, (int, float)):
        return fmt_number(float(v), lang)
    return str(v)[:120]


def csv_bytes(content: ReportContent) -> bytes:
    return output.safe_csv(pd.DataFrame(content.rows, columns=content.columns))


def slug(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "-", name).strip("-")[:60] or "report"


def app_url(workspace_id: str) -> str | None:
    base = mailer.web_base_url()
    return f"{base}/workspaces/{workspace_id}/settings/reports" if base else None


def alert_line(cond: dict[str, Any], content: ReportContent, previous: float | None, lang: str) -> str:
    from pycaret_server.analyst_reports import alerts

    v = content.value if content.value is not None else 0.0
    pct = alerts.change_pct(v, previous)
    is_pct = cond["op"] in alerts.PCT_OPS
    return tr(
        lang,
        cond["op"],
        label=content.value_label or content.title,
        v=fmt_number(v, lang, content.unit, content.currency),
        x=fmt_number(cond["value"], lang) if is_pct else fmt_number(cond["value"], lang, content.unit, content.currency),
        p=fmt_number(abs(pct), lang) if pct is not None else "",
        prev=fmt_number(previous, lang, content.unit, content.currency) if previous is not None else "",
    )


def build_message(
    *,
    name: str,
    workspace_id: str,
    content: ReportContent,
    lang: str,
    alert_text: str | None,
    csv: bytes | None,
    attached: bool,
    max_rows: int,
) -> tuple[str, str, str]:
    """``(subject, text, html)`` of the report mail."""
    shown = content.rows[:max_rows]
    extra = len(content.rows) - len(shown)
    lines: list[str] = []
    if alert_text:
        lines.append(alert_text)
    elif content.value is not None:
        lines.append(
            f"{content.value_label or content.title}: "
            f"{fmt_number(content.value, lang, content.unit, content.currency)}"
        )
    if content.definition:
        lines.append(tr(lang, "definition", d=content.definition))
    if content.truncated_input:
        lines.append(tr(lang, "truncated_input"))
    if extra > 0:
        lines.append(tr(lang, "more" if attached else "more_noattach", n=extra))
    if csv is not None and not attached and content.rows:
        lines.append(tr(lang, "too_big", mb=len(csv) / (1024 * 1024)))
    lines.append(tr(lang, "ranat", when=datetime.now(UTC).strftime("%Y-%m-%d %H:%M")))
    link = app_url(workspace_id)
    heading = tr(lang, "alert_head", name=name) if alert_text else name
    label = tr(lang, "open")
    page = mailer.render_html(
        heading=heading, paragraphs=lines, cta=(label, link) if link else None
    )
    table_text, table_html = "", ""
    if content.rows and content.columns:
        table_text = "\n".join(
            [" | ".join(content.columns), *[" | ".join(_cell(c, lang) for c in r) for r in shown]]
        )
        head = "".join(
            '<th style="text-align:left;padding:6px 8px;border-bottom:1px solid #e4e4e7;'
            f'font-size:12px;color:#71717a;">{html.escape(c)}</th>'
            for c in content.columns
        )
        body = "".join(
            "<tr>"
            + "".join(
                '<td style="padding:6px 8px;border-bottom:1px solid #f4f4f5;font-size:13px;color:#27272a;'
                + ("text-align:right;" if isinstance(c, (int, float)) and not isinstance(c, bool) else "")
                + f'">{html.escape(_cell(c, lang))}</td>'
                for c in r
            )
            + "</tr>"
            for r in shown
        )
        table_html = (
            '<table role="table" style="border-collapse:collapse;width:100%;margin:8px 0 16px;">'
            f"<thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>"
        )
    else:
        table_text = tr(lang, "empty")
        table_html = f'<p style="font-size:13px;color:#71717a;">{html.escape(table_text)}</p>'
    # The table sits between the summary lines and the button.
    spot = page.find('<p style="margin:24px 0;">')
    if spot < 0:
        spot = page.find("</div></div></body>")
    page = page[:spot] + table_html + page[spot:]
    text = "\n".join(lines) + f"\n\n{table_text}\n" + (f"\n{label}: {link}\n" if link else "")
    subject = tr(lang, "subject_alert", name=name) if alert_text else name
    return subject, text, page
