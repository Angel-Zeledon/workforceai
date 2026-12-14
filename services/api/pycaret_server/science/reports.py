"""Science reports: validate blocks and export them as Markdown, LaTeX or HTML (MathML).

A report is an ordered list of blocks: ``heading``, ``text`` (Markdown subset with ``$..$`` /
``$$..$$`` math), ``equation`` (LaTeX) and ``run`` (embeds a stored run: tool, parameters, time and
its result blocks, so the document says how every number was produced).
"""

from __future__ import annotations

import json
import re
from html import escape
from typing import Any

from fastapi import status

from pycaret_server.errors import ApiError
from pycaret_server.science import catalog, latex

MAX_BLOCKS = 200
MAX_TEXT = 20_000
FORMATS = ("md", "tex", "html")
_TYPES = ("heading", "text", "equation", "run")


def _bad(reason: str) -> ApiError:
    return ApiError(
        status.HTTP_422_UNPROCESSABLE_CONTENT,
        "science_bad_input",
        f"the report is not valid ({reason})",
        detail=f"The report is not valid ({reason}).",
        detail_es=f"El informe no es válido ({reason}).",
    )


def clean_blocks(blocks: Any) -> list[dict[str, Any]]:
    if not isinstance(blocks, list) or len(blocks) > MAX_BLOCKS:
        raise _bad("blocks")
    out: list[dict[str, Any]] = []
    for b in blocks:
        if not isinstance(b, dict) or b.get("type") not in _TYPES:
            raise _bad("block type")
        t = b["type"]
        if t == "run":
            if not isinstance(b.get("run_id"), str):
                raise _bad("run_id")
            idx = b.get("blocks")
            item: dict[str, Any] = {"type": "run", "run_id": b["run_id"]}
            if isinstance(idx, list):
                try:
                    item["blocks"] = [int(i) for i in idx][:60]
                except (TypeError, ValueError):
                    raise _bad("blocks") from None
            out.append(item)
        else:
            key = "latex" if t == "equation" else "text"
            v = b.get(key)
            if not isinstance(v, str) or len(v) > MAX_TEXT:
                raise _bad(key)
            out.append({"type": t, key: v})
    return out


def run_ids(blocks: list[dict[str, Any]]) -> list[str]:
    return [b["run_id"] for b in blocks if b["type"] == "run"]


def _lab(v: Any, lang: str) -> str:
    if isinstance(v, dict):
        return str(v.get(lang) or v.get("en") or "")
    return "" if v is None else str(v)


def _fmt(v: Any) -> str:
    if isinstance(v, float):
        return f"{v:.6g}"
    return "" if v is None else str(v)


_T = {
    "en": {"tool": "Tool", "params": "Parameters", "when": "Run on", "series": "Series"},
    "es": {"tool": "Herramienta", "params": "Parámetros", "when": "Ejecutado el", "series": "Serie"},
}


def _tool_title(tool_id: str, lang: str) -> str:
    t = catalog.get(tool_id)
    return _lab(t.title, lang) if t else tool_id


def _params_json(params: dict[str, Any]) -> str:
    def trim(v: Any) -> Any:
        if isinstance(v, dict):
            return {k: ("<data>" if k in ("columns", "content_b64") else trim(x)) for k, x in v.items()}
        return v

    return json.dumps(trim(params), ensure_ascii=False, sort_keys=True)[:2000]


def _plot_rows(b: dict[str, Any]) -> tuple[list[str], list[list[Any]]]:
    rows: list[list[Any]] = []
    for s in b.get("series", []):
        xs, ys = s.get("x", []), s.get("y", [])
        step = max(1, len(xs) // 25)
        for i in range(0, len(xs), step):
            rows.append([_lab(s.get("name"), "en"), xs[i], ys[i]])
    return ["series", "x", "y"], rows[:200]


_INLINE = re.compile(r"(\$\$.+?\$\$|\$[^$\n]+?\$|\*\*.+?\*\*|\*[^*\n]+?\*|`[^`\n]+?`)", re.S)
_TEX_ESC = {
    "\\": r"\textbackslash{}", "&": r"\&", "%": r"\%", "$": r"\$", "#": r"\#", "_": r"\_",
    "{": r"\{", "}": r"\}", "~": r"\textasciitilde{}", "^": r"\textasciicircum{}",
}


def _tex_escape(s: str) -> str:
    return "".join(_TEX_ESC.get(c, c) for c in s)


def _inline_tex(s: str) -> str:
    out = []
    for part in _INLINE.split(s):
        if part.startswith("$$") and part.endswith("$$") and len(part) > 4:
            out.append("\\[" + part[2:-2] + "\\]")
        elif part.startswith("$") and part.endswith("$") and len(part) > 2:
            out.append("$" + part[1:-1] + "$")
        elif part.startswith("**") and part.endswith("**") and len(part) > 4:
            out.append("\\textbf{" + _tex_escape(part[2:-2]) + "}")
        elif part.startswith("*") and part.endswith("*") and len(part) > 2:
            out.append("\\emph{" + _tex_escape(part[1:-1]) + "}")
        elif part.startswith("`") and part.endswith("`") and len(part) > 2:
            out.append("\\texttt{" + _tex_escape(part[1:-1]) + "}")
        else:
            out.append(_tex_escape(part))
    return "".join(out)


def _inline_html(s: str) -> str:
    out = []
    for part in _INLINE.split(s):
        if part.startswith("$$") and part.endswith("$$") and len(part) > 4:
            out.append(latex.to_mathml(part[2:-2], display=True))
        elif part.startswith("$") and part.endswith("$") and len(part) > 2:
            out.append(latex.to_mathml(part[1:-1]))
        elif part.startswith("**") and part.endswith("**") and len(part) > 4:
            out.append("<strong>" + escape(part[2:-2]) + "</strong>")
        elif part.startswith("*") and part.endswith("*") and len(part) > 2:
            out.append("<em>" + escape(part[1:-1]) + "</em>")
        elif part.startswith("`") and part.endswith("`") and len(part) > 2:
            out.append("<code>" + escape(part[1:-1]) + "</code>")
        else:
            out.append(escape(part))
    return "".join(out)


def _paragraphs(text: str) -> list[tuple[str, list[str]]]:
    """``("p", [text])`` or ``("ul", [items])`` groups of a Markdown subset."""
    groups: list[tuple[str, list[str]]] = []
    for para in re.split(r"\n\s*\n", text.strip()):
        lines = [ln for ln in para.splitlines() if ln.strip()]
        if lines and all(re.match(r"\s*[-*]\s+", ln) for ln in lines):
            groups.append(("ul", [re.sub(r"^\s*[-*]\s+", "", ln) for ln in lines]))
        elif lines:
            groups.append(("p", [" ".join(ln.strip() for ln in lines)]))
    return groups


def _run_blocks(run: Any, spec: dict[str, Any]) -> list[dict[str, Any]]:
    blocks = list((run.result or {}).get("blocks") or [])
    idx = spec.get("blocks")
    return [blocks[i] for i in idx if 0 <= i < len(blocks)] if isinstance(idx, list) else blocks


def export(name: str, blocks: list[dict[str, Any]], runs: dict[str, Any], fmt: str, lang: str) -> str:
    if fmt not in FORMATS:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "science_export_format",
            "export format must be md, tex or html", formats=list(FORMATS),
        )
    lang = lang if lang in ("en", "es") else "en"
    return {"md": _md, "tex": _tex, "html": _html}[fmt](name, blocks, runs, lang)


def _table_md(cols: list[str], rows: list[list[Any]]) -> str:
    head = "| " + " | ".join(c.replace("|", "/") for c in cols) + " |\n|" + "---|" * len(cols) + "\n"
    return head + "".join("| " + " | ".join(_fmt(c).replace("|", "/") for c in r) + " |\n" for r in rows)


def _md(name: str, blocks: list[dict[str, Any]], runs: dict[str, Any], lang: str) -> str:
    t = _T[lang]
    out = [f"# {name}\n"]
    for b in blocks:
        if b["type"] == "heading":
            out.append(f"\n## {b['text']}\n")
        elif b["type"] == "text":
            out.append("\n" + b["text"] + "\n")
        elif b["type"] == "equation":
            out.append(f"\n$$\n{b['latex']}\n$$\n")
        else:
            run = runs.get(b["run_id"])
            if run is None:
                continue
            title = run.name or _tool_title(run.tool, lang)
            out.append(
                f"\n### {title}\n\n- {t['tool']}: `{run.tool}`\n- {t['when']}: {run.created_at:%Y-%m-%d %H:%M} UTC\n"
                f"- {t['params']}: `{_params_json(run.params)}`\n"
            )
            for rb in _run_blocks(run, b):
                ty = rb.get("type")
                if ty == "table":
                    out.append(f"\n**{_lab(rb.get('title'), lang)}**\n\n" + _table_md([_lab(c, lang) for c in rb["columns"]], rb["rows"]))
                elif ty == "scalars":
                    items = "".join(f"- {_lab(i['label'], lang)}: {_fmt(i['value'])} {i.get('unit') or ''}\n" for i in rb["items"])
                    out.append(f"\n**{_lab(rb.get('title'), lang)}**\n\n" + items)
                elif ty == "equation":
                    out.append(f"\n$$\n{rb['latex']}\n$$\n")
                elif ty == "text":
                    out.append("\n" + _lab(rb["text"], lang) + "\n")
                elif ty == "plot":
                    cols, rows = _plot_rows(rb)
                    out.append(f"\n**{_lab(rb.get('title'), lang)}** ({t['series']})\n\n" + _table_md(cols, rows))
                elif ty == "molecule":
                    out.append(f"\nSMILES: `{rb.get('smiles', '')}`\n")
    return "".join(out)


def _tabular_tex(cols: list[str], rows: list[list[Any]]) -> str:
    spec = "l" * max(1, len(cols))
    body = "".join(" & ".join(_tex_escape(_fmt(c)) for c in r) + " \\\\\n" for r in rows)
    head = " & ".join(_tex_escape(c) for c in cols) + " \\\\\n\\hline\n"
    return f"\\begin{{tabular}}{{{spec}}}\n\\hline\n" + head + body + "\\hline\n\\end{tabular}\n"


def _tex(name: str, blocks: list[dict[str, Any]], runs: dict[str, Any], lang: str) -> str:
    t = _T[lang]
    babel = "spanish" if lang == "es" else "english"
    out = [
        "\\documentclass[11pt]{article}\n\\usepackage[utf8]{inputenc}\n\\usepackage[T1]{fontenc}\n\\usepackage{amsmath,amssymb}\n",
        f"\\usepackage[{babel}]{{babel}}\n\\usepackage[margin=2.5cm]{{geometry}}\n",
        f"\\title{{{_tex_escape(name)}}}\n\\date{{}}\n\\begin{{document}}\n\\maketitle\n",
    ]
    for b in blocks:
        if b["type"] == "heading":
            out.append(f"\\section{{{_tex_escape(b['text'])}}}\n")
        elif b["type"] == "text":
            for kind, items in _paragraphs(b["text"]):
                if kind == "ul":
                    out.append("\\begin{itemize}\n" + "".join(f"\\item {_inline_tex(i)}\n" for i in items) + "\\end{itemize}\n")
                else:
                    out.append(_inline_tex(items[0]) + "\n\n")
        elif b["type"] == "equation":
            out.append("\\begin{equation*}\n" + b["latex"] + "\n\\end{equation*}\n")
        else:
            run = runs.get(b["run_id"])
            if run is None:
                continue
            title = run.name or _tool_title(run.tool, lang)
            out.append(
                f"\\subsection{{{_tex_escape(title)}}}\n\\begin{{itemize}}\n"
                f"\\item {t['tool']}: \\texttt{{{_tex_escape(run.tool)}}}\n\\item {t['when']}: {run.created_at:%Y-%m-%d %H:%M} UTC\n"
                f"\\item {t['params']}: \\texttt{{{_tex_escape(_params_json(run.params))}}}\n\\end{{itemize}}\n"
            )
            for rb in _run_blocks(run, b):
                ty = rb.get("type")
                title_tex = _tex_escape(_lab(rb.get("title"), lang))
                if ty == "table":
                    out.append(f"\\paragraph{{{title_tex}}}\n\\begin{{center}}\n" + _tabular_tex([_lab(c, lang) for c in rb["columns"]], rb["rows"]) + "\\end{center}\n")
                elif ty == "scalars":
                    items = "".join(
                        f"\\item {_tex_escape(_lab(i['label'], lang))}: {_tex_escape(_fmt(i['value']))} {_tex_escape(i.get('unit') or '')}\n"
                        for i in rb["items"]
                    )
                    out.append(f"\\paragraph{{{title_tex}}}\n\\begin{{itemize}}\n" + items + "\\end{itemize}\n")
                elif ty == "equation":
                    out.append("\\begin{equation*}\n" + rb["latex"] + "\n\\end{equation*}\n")
                elif ty == "text":
                    out.append(_tex_escape(_lab(rb["text"], lang)) + "\n\n")
                elif ty == "plot":
                    cols, rows = _plot_rows(rb)
                    out.append(f"\\paragraph{{{title_tex}}}\n\\begin{{center}}\n" + _tabular_tex(cols, rows) + "\\end{center}\n")
                elif ty == "molecule":
                    out.append(f"SMILES: \\texttt{{{_tex_escape(rb.get('smiles', ''))}}}\n\n")
    out.append("\\end{document}\n")
    return "".join(out)


def _table_html(cols: list[str], rows: list[list[Any]]) -> str:
    head = "<thead><tr>" + "".join(f"<th>{escape(c)}</th>" for c in cols) + "</tr></thead>"
    body = "".join("<tr>" + "".join(f"<td>{escape(_fmt(c))}</td>" for c in r) + "</tr>" for r in rows)
    return f"<table>{head}<tbody>{body}</tbody></table>"


def _html(name: str, blocks: list[dict[str, Any]], runs: dict[str, Any], lang: str) -> str:
    t = _T[lang]
    out = [
        f'<!doctype html><html lang="{lang}"><head><meta charset="utf-8"><title>{escape(name)}</title>'
        "<style>body{font:16px/1.5 system-ui,sans-serif;max-width:52rem;margin:2rem auto;padding:0 1rem}"
        "table{border-collapse:collapse;margin:.5rem 0}td,th{border:1px solid #bbb;padding:.2rem .5rem;text-align:left}"
        f"code{{background:#f2f2f2;padding:0 .2rem}}</style></head><body><h1>{escape(name)}</h1>"
    ]
    for b in blocks:
        if b["type"] == "heading":
            out.append(f"<h2>{escape(b['text'])}</h2>")
        elif b["type"] == "text":
            for kind, items in _paragraphs(b["text"]):
                if kind == "ul":
                    out.append("<ul>" + "".join(f"<li>{_inline_html(i)}</li>" for i in items) + "</ul>")
                else:
                    out.append(f"<p>{_inline_html(items[0])}</p>")
        elif b["type"] == "equation":
            out.append(latex.to_mathml(b["latex"], display=True))
        else:
            run = runs.get(b["run_id"])
            if run is None:
                continue
            title = run.name or _tool_title(run.tool, lang)
            out.append(
                f"<h3>{escape(title)}</h3><p><small>{t['tool']}: <code>{escape(run.tool)}</code> · {t['when']}: "
                f"{run.created_at:%Y-%m-%d %H:%M} UTC<br>{t['params']}: <code>{escape(_params_json(run.params))}</code></small></p>"
            )
            for rb in _run_blocks(run, b):
                ty = rb.get("type")
                h4 = f"<h4>{escape(_lab(rb.get('title'), lang))}</h4>"
                if ty == "table":
                    out.append(h4 + _table_html([_lab(c, lang) for c in rb["columns"]], rb["rows"]))
                elif ty == "scalars":
                    items = "".join(
                        f"<li>{escape(_lab(i['label'], lang))}: {escape(_fmt(i['value']))} {escape(i.get('unit') or '')}</li>"
                        for i in rb["items"]
                    )
                    out.append(h4 + "<ul>" + items + "</ul>")
                elif ty == "equation":
                    out.append(latex.to_mathml(rb["latex"], display=True))
                elif ty == "text":
                    out.append(f"<p>{escape(_lab(rb['text'], lang))}</p>")
                elif ty == "plot":
                    cols, rows = _plot_rows(rb)
                    out.append(h4 + _table_html(cols, rows))
                elif ty == "molecule":
                    out.append(f"<p>SMILES: <code>{escape(rb.get('smiles', ''))}</code></p>")
    out.append("</body></html>")
    return "".join(out)
