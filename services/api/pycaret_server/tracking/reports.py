"""Shareable reports: strict content validation, versioning and the HTML / PDF renderers.

A report is a title plus an ordered list of blocks (text, charts and tables of
tracked runs). Saving never edits a version: every change adds one. The blocks
only hold run ids; exports read the numbers live, and only for the runs the
caller may read (any other run is shown as "run not available").
"""

from __future__ import annotations

import html
import json
import math
import re
from datetime import UTC, datetime
from typing import Annotated, Any, Literal

from fastapi import status
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError, field_validator
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from pycaret_server.config import get_settings
from pycaret_server.db import TrackingReport, TrackingReportVersion
from pycaret_server.errors import ApiError
from pycaret_server.tracking import service as svc

NL = chr(10)
MAX_TITLE = 200
MAX_NOTE = 280
MAX_TEXT = 20_000
MAX_RUNS = 20
MAX_COLUMNS = 30
MAX_KEY = 250
_COLUMN = re.compile(r"^(params|metrics)\..{1,250}$", re.DOTALL)

# ------------------------------------------------------------------ content model

RunId = Annotated[str, StringConstraints(min_length=1, max_length=64)]


def _column(value: str) -> str:
    if not _COLUMN.match(value) or any(ord(c) < 32 for c in value):
        raise ValueError("a column is `params.<key>` or `metrics.<key>`")
    return value


class _Block(BaseModel):
    model_config = ConfigDict(extra="forbid")


class MarkdownBlock(_Block):
    type: Literal["markdown"]
    text: str = Field(max_length=MAX_TEXT)


class ChartBlock(_Block):
    type: Literal["chart"]
    run_ids: list[RunId] = Field(max_length=MAX_RUNS)
    metric: str = Field(default="", max_length=MAX_KEY)
    x: Literal["step", "time"] = "step"
    smoothing: float = Field(default=0.0, ge=0.0, le=0.99)
    log_y: bool = False


class TableBlock(_Block):
    type: Literal["table"]
    run_ids: list[RunId] = Field(max_length=MAX_RUNS)
    columns: list[str] = Field(default_factory=list, max_length=MAX_COLUMNS)


    @field_validator("columns")
    @classmethod
    def _cols(cls, v: list[str]) -> list[str]:
        return [_column(c) for c in v]


class ParamsDiffBlock(_Block):
    type: Literal["params_diff"]
    run_ids: list[RunId] = Field(max_length=MAX_RUNS)


class ScatterBlock(_Block):
    type: Literal["scatter"]
    run_ids: list[RunId] = Field(max_length=MAX_RUNS)
    x: str = Field(default="", max_length=MAX_KEY + 8)
    y: str = Field(default="", max_length=MAX_KEY + 8)

    @field_validator("x", "y")
    @classmethod
    def _axis(cls, v: str) -> str:
        return _column(v) if v else v


class ParallelBlock(_Block):
    type: Literal["parallel"]
    run_ids: list[RunId] = Field(max_length=MAX_RUNS)
    columns: list[str] = Field(default_factory=list, max_length=MAX_COLUMNS)


    @field_validator("columns")
    @classmethod
    def _cols(cls, v: list[str]) -> list[str]:
        return [_column(c) for c in v]


Block = Annotated[
    MarkdownBlock | ChartBlock | TableBlock | ParamsDiffBlock | ScatterBlock | ParallelBlock,
    Field(discriminator="type"),
]


class Content(BaseModel):
    model_config = ConfigDict(extra="forbid")
    blocks: list[Block] = Field(default_factory=list)


def _invalid(reason: str) -> ApiError:
    return ApiError(
        status.HTTP_422_UNPROCESSABLE_CONTENT,
        "tracking_report_invalid",
        f"the report is not valid: {reason}",
        reason=reason[:300],
    )


def clean_title(value: Any) -> str:
    title = value.strip() if isinstance(value, str) else ""
    if not title or len(title) > MAX_TITLE or any(ord(c) < 32 for c in title):
        raise _invalid(f"the title needs 1 to {MAX_TITLE} characters")
    return title


def clean_note(value: Any) -> str | None:
    if value is None or value == "":
        return None
    if not isinstance(value, str) or len(value) > MAX_NOTE:
        raise _invalid(f"the note has at most {MAX_NOTE} characters")
    return value


def parse_content(raw: Any) -> dict[str, Any]:
    """Validated, normalised content (``{"blocks": [...]}``) or a coded 422."""
    s = get_settings()
    if raw is None:
        raw = {"blocks": []}
    if not isinstance(raw, dict):
        raise _invalid("content must be an object with a list of blocks")
    blocks = raw.get("blocks")
    if isinstance(blocks, list) and len(blocks) > s.tracking_max_report_blocks:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "tracking_report_too_many_blocks",
            f"a report has at most {s.tracking_max_report_blocks} blocks",
            max=s.tracking_max_report_blocks,
        )
    try:
        size = len(json.dumps(raw, ensure_ascii=False, default=str).encode("utf-8"))
    except (TypeError, ValueError):
        raise _invalid("content is not valid JSON") from None
    if size > s.tracking_max_report_bytes:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "tracking_report_too_large",
            f"a report is at most {s.tracking_max_report_bytes} bytes",
            max=s.tracking_max_report_bytes,
        )
    try:
        parsed = Content.model_validate(raw)
    except ValidationError as err:
        first = err.errors()[0]
        where = ".".join(str(p) for p in first.get("loc", ()))
        raise _invalid(f"{where}: {first.get('msg', 'invalid')}" if where else str(first.get("msg"))) from None
    return parsed.model_dump(mode="json")


# ------------------------------------------------------------------ storage


def _now() -> datetime:
    return datetime.now(UTC)


def summary(r: TrackingReport) -> dict[str, Any]:
    return {
        "id": r.id,
        "workspace_id": r.workspace_id,
        "project_id": r.project_id,
        "title": r.title,
        "current_version": r.current_version,
        "created_by": r.created_by,
        "updated_by": r.updated_by,
        "created_at": _iso(r.created_at),
        "updated_at": _iso(r.updated_at),
    }


def _iso(dt: datetime | None) -> str | None:
    if dt is None:
        return None
    u = svc.utc(dt)
    return u.isoformat() if u else None


def version_of(db: Session, report_id: str, version: int) -> TrackingReportVersion:
    v = db.scalar(
        select(TrackingReportVersion).where(
            TrackingReportVersion.report_id == report_id, TrackingReportVersion.version == version
        )
    )
    if v is None:
        raise ApiError(
            status.HTTP_404_NOT_FOUND, "tracking_report_version_not_found", "report version not found"
        )
    return v


def full(r: TrackingReport, v: TrackingReportVersion) -> dict[str, Any]:
    """The report row with the content, title and note of version ``v``."""
    out = summary(r)
    out["title"] = v.title if v.version != r.current_version else r.title
    out["content"] = v.content
    out["version"] = v.version
    out["note"] = v.note
    return out


def version_info(v: TrackingReportVersion) -> dict[str, Any]:
    return {
        "version": v.version,
        "title": v.title,
        "note": v.note,
        "created_by": v.created_by,
        "created_at": _iso(v.created_at),
    }


def create(
    db: Session,
    user: Any,
    workspace_id: str,
    project_id: str | None,
    title: str,
    content: dict[str, Any],
) -> tuple[TrackingReport, TrackingReportVersion]:
    r = TrackingReport(
        workspace_id=workspace_id,
        project_id=project_id,
        title=title,
        current_version=1,
        created_by=user.id,
        updated_by=user.id,
    )
    db.add(r)
    db.flush()
    v = TrackingReportVersion(
        report_id=r.id, version=1, title=title, content=content, note=None, created_by=user.id
    )
    db.add(v)
    db.commit()
    db.refresh(r)
    return r, v


def save(
    db: Session,
    user: Any,
    r: TrackingReport,
    title: str,
    content: dict[str, Any],
    note: str | None,
) -> tuple[TrackingReport, TrackingReportVersion]:
    """Add a version; identical title and content return the current one unchanged."""
    cur = version_of(db, r.id, r.current_version)
    if cur.title == title and cur.content == content:
        return r, cur
    nxt = r.current_version + 1
    v = TrackingReportVersion(
        report_id=r.id, version=nxt, title=title, content=content, note=note, created_by=user.id
    )
    db.add(v)
    r.title = title
    r.current_version = nxt
    r.updated_by = user.id
    r.updated_at = _now()
    db.flush()
    prune(db, r)
    db.commit()
    db.refresh(r)
    return r, v


def prune(db: Session, r: TrackingReport) -> None:
    """Drop the oldest versions beyond the cap; the current one always stays."""
    cap = get_settings().tracking_max_report_versions
    count = int(
        db.scalar(
            select(func.count())
            .select_from(TrackingReportVersion)
            .where(TrackingReportVersion.report_id == r.id)
        )
        or 0
    )
    extra = count - cap
    if extra <= 0:
        return
    old = list(
        db.scalars(
            select(TrackingReportVersion.version)
            .where(
                TrackingReportVersion.report_id == r.id,
                TrackingReportVersion.version != r.current_version,
            )
            .order_by(TrackingReportVersion.version)
            .limit(extra)
        )
    )
    if old:
        db.execute(
            delete(TrackingReportVersion).where(
                TrackingReportVersion.report_id == r.id, TrackingReportVersion.version.in_(old)
            )
        )


# ------------------------------------------------------------------ data for exports

_STRINGS = {
    "en": {
        "na": "run not available",
        "no_runs": "No runs selected.",
        "no_metric": "Pick a metric to draw this chart.",
        "no_cols": "No columns selected.",
        "no_data": "No data to show.",
        "run": "Run",
        "version": "Version",
        "same": "identical parameters hidden",
        "no_diff": "The runs have the same parameters.",
        "page": "Page",
        "missing": "run(s) not available",
    },
    "es": {
        "na": "run no disponible",
        "no_runs": "No hay runs seleccionados.",
        "no_metric": "Elige una metrica para dibujar este grafico.",
        "no_cols": "No hay columnas seleccionadas.",
        "no_data": "No hay datos que mostrar.",
        "run": "Run",
        "version": "Version",
        "same": "parametros iguales ocultos",
        "no_diff": "Los runs tienen los mismos parametros.",
        "page": "Pagina",
        "missing": "run(s) no disponibles",
    },
}


class Data:
    """Live numbers of the runs a report mentions, limited to the runs ``user`` can read."""

    def __init__(self, db: Session, user: Any, blocks: list[dict[str, Any]], lang: str = "en") -> None:
        self.db = db
        self.t = _STRINGS.get(lang, _STRINGS["en"])
        self.names: dict[str, str] = {}
        wanted: list[str] = []
        for b in blocks:
            for rid in b.get("run_ids", []) or []:
                if rid not in wanted:
                    wanted.append(rid)
        self.denied: set[str] = set()
        for rid in wanted:
            try:
                _run, tr, _ws = svc.code_run(db, user, rid, "viewer")
                self.names[rid] = tr.name or rid[:8]
            except ApiError:
                self.denied.add(rid)
        ok = list(self.names)
        self.latest = svc.latest_metrics_of(db, ok)
        self.params = svc.kv_of_many(db, ok, "param")
        self._hist: dict[tuple[str, str], list[dict[str, Any]]] = {}

    def readable(self, ids: list[str]) -> list[str]:
        return [r for r in ids if r in self.names]

    def missing(self, ids: list[str]) -> int:
        return len([r for r in ids if r not in self.names])

    def history(self, rid: str, key: str) -> list[dict[str, Any]]:
        k = (rid, key)
        if k not in self._hist:
            self._hist[k] = svc.metric_history(self.db, rid, key, 400).get(key, [])
        return self._hist[k]

    def value(self, rid: str, col: str) -> Any:
        kind, _, key = col.partition(".")
        if kind == "metrics":
            return self.latest.get(rid, {}).get(key)
        return self.params.get(rid, {}).get(key)


def _num(v: Any) -> float | None:
    if v is None or isinstance(v, bool):
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def _fmt(v: Any) -> str:
    if v is None:
        return ""
    f = _num(v)
    if f is None or isinstance(v, str) and not re.fullmatch(r"\s*[-+0-9.eE]+\s*", v):
        return str(v)
    if f != 0 and (abs(f) >= 1e6 or abs(f) < 1e-3):
        return f"{f:.3g}"
    return f"{f:.4g}"


def series(data: Data, b: dict[str, Any]) -> list[tuple[str, list[tuple[float, float]]]]:
    """``(run label, [(x, y)])`` of a chart block: EMA smoothing, optional log scale."""
    out: list[tuple[str, list[tuple[float, float]]]] = []
    sm = float(b.get("smoothing") or 0.0)
    for rid in data.readable(b["run_ids"]):
        pts = data.history(rid, b["metric"])
        if not pts:
            continue
        t0 = next((p["timestamp"] for p in pts if p.get("timestamp") is not None), 0)
        prev: float | None = None
        line: list[tuple[float, float]] = []
        for p in pts:
            y = _num(p["value"])
            if y is None:
                continue
            if sm > 0:
                prev = y if prev is None else prev * sm + (1 - sm) * y
                y = prev
            if b.get("x") == "time":
                x = ((p.get("timestamp") or t0) - t0) / 1000.0
            else:
                x = float(p["step"])
            if b.get("log_y") and y <= 0:
                continue
            line.append((x, y))
        if line:
            out.append((data.names[rid], line))
    return out


def diff_rows(data: Data, ids: list[str]) -> tuple[list[tuple[str, list[str]]], int]:
    """Parameters whose value differs between the runs, and the count of identical ones."""
    keys = sorted({k for r in ids for k in data.params.get(r, {})})
    rows: list[tuple[str, list[str]]] = []
    same = 0
    for k in keys:
        vals = [data.params.get(r, {}).get(k, "") for r in ids]
        if len(set(vals)) > 1:
            rows.append((k, vals))
        else:
            same += 1
    return rows, same


def col_label(col: str) -> str:
    return col.partition(".")[2]


# ------------------------------------------------------------------ markdown (small, safe)

_PH = chr(0xE000)
_PH_END = chr(0xE001)


def _inline(text: str) -> str:
    """Escape first, then bold / italic / code / http(s) links on the escaped text."""
    esc = html.escape(text, quote=True)
    codes: list[str] = []

    def stash(m: re.Match[str]) -> str:
        codes.append(f"<code>{m.group(1)}</code>")
        return f"{_PH}{len(codes) - 1}{_PH_END}"

    esc = re.sub(r"`([^`]+)`", stash, esc)
    esc = re.sub(
        r"\[([^\]]+)\]\((https?://[^\s)]+)\)",
        lambda m: f'<a href="{m.group(2)}" rel="noopener noreferrer nofollow">{m.group(1)}</a>',
        esc,
    )
    esc = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", esc)
    esc = re.sub(r"(?<![*\w])\*([^*\s][^*]*)\*(?![*\w])", r"<em>\1</em>", esc)
    return re.sub(f"{_PH}(\\d+){_PH_END}", lambda m: codes[int(m.group(1))], esc)


def markdown_blocks(text: str) -> list[tuple[str, Any]]:
    """Parse into ``("h", (level, text))``, ``("p", text)``, ``("ul"|"ol", [items])``, ``("code", text)``."""
    out: list[tuple[str, Any]] = []
    lines = text.replace(chr(13), "").split(NL)
    i = 0
    para: list[str] = []

    def flush() -> None:
        if para:
            out.append(("p", " ".join(para)))
            para.clear()

    while i < len(lines):
        line = lines[i]
        s = line.strip()
        if s.startswith("```"):
            flush()
            i += 1
            buf: list[str] = []
            while i < len(lines) and not lines[i].strip().startswith("```"):
                buf.append(lines[i])
                i += 1
            out.append(("code", NL.join(buf)))
            i += 1
            continue
        m = re.match(r"^(#{1,6})\s+(.*)$", s)
        if m:
            flush()
            out.append(("h", (len(m.group(1)), m.group(2))))
        elif re.match(r"^([-*+])\s+", s) or re.match(r"^\d+[.)]\s+", s):
            flush()
            ordered = bool(re.match(r"^\d+[.)]\s+", s))
            items: list[str] = []
            while i < len(lines):
                t = lines[i].strip()
                mm = re.match(r"^(?:\d+[.)]|[-*+])\s+(.*)$", t)
                if not mm or bool(re.match(r"^\d+[.)]\s+", t)) != ordered:
                    break
                items.append(mm.group(1))
                i += 1
            out.append(("ol" if ordered else "ul", items))
            continue
        elif not s:
            flush()
        else:
            para.append(s)
        i += 1
    flush()
    return out


def markdown_html(text: str) -> str:
    parts: list[str] = []
    for kind, val in markdown_blocks(text):
        if kind == "h":
            lvl = min(6, val[0] + 1)
            parts.append(f"<h{lvl}>{_inline(val[1])}</h{lvl}>")
        elif kind == "p":
            parts.append(f"<p>{_inline(val)}</p>")
        elif kind in ("ul", "ol"):
            parts.append(f"<{kind}>" + "".join(f"<li>{_inline(x)}</li>" for x in val) + f"</{kind}>")
        else:
            parts.append(f"<pre><code>{html.escape(val)}</code></pre>")
    return NL.join(parts)


def plain_inline(text: str) -> str:
    t = re.sub(r"\[([^\]]+)\]\((https?://[^\s)]+)\)", r"\1 (\2)", text)
    t = re.sub(r"\*\*([^*]+)\*\*", r"\1", t)
    t = re.sub(r"`([^`]+)`", r"\1", t)
    return re.sub(r"(?<![*\w])\*([^*\s][^*]*)\*(?![*\w])", r"\1", t)


# ------------------------------------------------------------------ HTML

PALETTE = ["#2563eb", "#dc2626", "#16a34a", "#d97706", "#7c3aed", "#0891b2", "#db2777", "#4b5563"]
CSP = "default-src 'none'; style-src 'unsafe-inline'; img-src data:"

_CSS = """
body{font-family:Helvetica,Arial,sans-serif;color:#18181b;background:#fff;margin:0;line-height:1.55}
main{max-width:860px;margin:0 auto;padding:32px 20px 24px}
h1{font-size:28px;margin:0 0 4px}h2{font-size:22px;margin:26px 0 8px}h3{font-size:18px;margin:20px 0 6px}
h4,h5,h6{font-size:15px;margin:16px 0 4px}
.meta{color:#52525b;font-size:13px;margin-bottom:20px}
p{margin:8px 0}code{background:#f4f4f5;padding:1px 4px;border-radius:3px;font-size:90%}
pre{background:#f4f4f5;padding:10px;border-radius:6px;overflow:auto}pre code{background:none;padding:0}
a{color:#1d4ed8}.blk{margin:18px 0}.note{color:#52525b;font-size:13px}
table{border-collapse:collapse;font-size:13px;width:100%}th,td{border:1px solid #e4e4e7;padding:4px 8px;text-align:left}
th{background:#f4f4f5}td.diff{background:#fef3c7}.wrap{overflow-x:auto}
svg{max-width:100%;height:auto}.legend{font-size:12px;color:#3f3f46;margin-top:2px}
.sw{display:inline-block;width:10px;height:10px;margin:0 4px 0 10px;border-radius:2px}
footer{border-top:1px solid #e4e4e7;margin-top:36px;padding-top:10px;color:#71717a;font-size:12px}
"""


def _e(x: Any) -> str:
    return html.escape(str(x), quote=True)


def _ticks(lo: float, hi: float, n: int = 4) -> list[float]:
    if hi == lo:
        return [lo]
    return [lo + (hi - lo) * i / n for i in range(n + 1)]


def svg_lines(items: list[tuple[str, list[tuple[float, float]]]], *, log_y: bool, xlabel: str) -> str:
    w, h, ml, mr, mt, mb = 640, 280, 56, 12, 10, 34
    xs = [p[0] for _, ln in items for p in ln]
    ys = [(math.log10(p[1]) if log_y else p[1]) for _, ln in items for p in ln]
    x0, x1 = min(xs), max(xs)
    y0, y1 = min(ys), max(ys)
    if x1 == x0:
        x1 = x0 + 1
    if y1 == y0:
        y0, y1 = y0 - 0.5, y1 + 0.5
    pad = (y1 - y0) * 0.05
    y0, y1 = y0 - pad, y1 + pad

    def px(x: float) -> float:
        return ml + (w - ml - mr) * (x - x0) / (x1 - x0)

    def py(y: float) -> float:
        v = math.log10(y) if log_y else y
        return mt + (h - mt - mb) * (1 - (v - y0) / (y1 - y0))

    g: list[str] = [f'<rect x="0" y="0" width="{w}" height="{h}" fill="#fff"/>']
    for t in _ticks(y0, y1):
        yy = mt + (h - mt - mb) * (1 - (t - y0) / (y1 - y0))
        label = _fmt(10**t if log_y else t)
        g.append(f'<line x1="{ml}" y1="{yy:.1f}" x2="{w - mr}" y2="{yy:.1f}" stroke="#e4e4e7"/>')
        g.append(f'<text x="{ml - 6}" y="{yy + 4:.1f}" font-size="10" text-anchor="end" fill="#52525b">{_e(label)}</text>')
    for t in _ticks(x0, x1):
        xx = px(t)
        g.append(f'<text x="{xx:.1f}" y="{h - mb + 14}" font-size="10" text-anchor="middle" fill="#52525b">{_e(_fmt(t))}</text>')
    g.append(f'<text x="{(ml + w - mr) / 2:.0f}" y="{h - 4}" font-size="10" text-anchor="middle" fill="#52525b">{_e(xlabel)}</text>')
    g.append(f'<line x1="{ml}" y1="{h - mb}" x2="{w - mr}" y2="{h - mb}" stroke="#a1a1aa"/>')
    for i, (_name, ln) in enumerate(items):
        pts = " ".join(f"{px(x):.1f},{py(y):.1f}" for x, y in ln)
        color = PALETTE[i % len(PALETTE)]
        if len(ln) == 1:
            g.append(f'<circle cx="{px(ln[0][0]):.1f}" cy="{py(ln[0][1]):.1f}" r="3" fill="{color}"/>')
        else:
            g.append(f'<polyline points="{pts}" fill="none" stroke="{color}" stroke-width="1.6"/>')
    return f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" role="img">{"".join(g)}</svg>'


def _legend(names: list[str]) -> str:
    return '<div class="legend">' + "".join(
        f'<span class="sw" style="background:{PALETTE[i % len(PALETTE)]}"></span>{_e(n)}'
        for i, n in enumerate(names)
    ) + "</div>"


def svg_scatter(points: list[tuple[str, float, float]], xl: str, yl: str) -> str:
    w, h, ml, mr, mt, mb = 640, 300, 56, 16, 10, 38
    xs = [p[1] for p in points]
    ys = [p[2] for p in points]
    x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
    if x1 == x0:
        x0, x1 = x0 - 0.5, x1 + 0.5
    if y1 == y0:
        y0, y1 = y0 - 0.5, y1 + 0.5

    def px(x: float) -> float:
        return ml + (w - ml - mr) * (x - x0) / (x1 - x0)

    def py(y: float) -> float:
        return mt + (h - mt - mb) * (1 - (y - y0) / (y1 - y0))

    g = [f'<rect width="{w}" height="{h}" fill="#fff"/>']
    for t in _ticks(y0, y1):
        g.append(f'<line x1="{ml}" y1="{py(t):.1f}" x2="{w - mr}" y2="{py(t):.1f}" stroke="#e4e4e7"/>')
        g.append(f'<text x="{ml - 6}" y="{py(t) + 4:.1f}" font-size="10" text-anchor="end" fill="#52525b">{_e(_fmt(t))}</text>')
    for t in _ticks(x0, x1):
        g.append(f'<text x="{px(t):.1f}" y="{h - mb + 14}" font-size="10" text-anchor="middle" fill="#52525b">{_e(_fmt(t))}</text>')
    g.append(f'<text x="{(ml + w - mr) / 2:.0f}" y="{h - 4}" font-size="11" text-anchor="middle" fill="#3f3f46">{_e(xl)}</text>')
    g.append(f'<text x="12" y="{(mt + h - mb) / 2:.0f}" font-size="11" text-anchor="middle" fill="#3f3f46" transform="rotate(-90 12 {(mt + h - mb) / 2:.0f})">{_e(yl)}</text>')
    for i, (name, x, y) in enumerate(points):
        g.append(
            f'<circle cx="{px(x):.1f}" cy="{py(y):.1f}" r="4.5" fill="{PALETTE[i % len(PALETTE)]}" fill-opacity="0.85">'
            f"<title>{_e(name)}</title></circle>"
        )
    return f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" role="img">{"".join(g)}</svg>'


def parallel_axes(data: Data, ids: list[str], cols: list[str]) -> tuple[list[list[float | None]], list[tuple[float, float]]]:
    """Per run a list of positions 0..1 per column (categories by order of appearance)."""
    norm: list[list[float | None]] = [[None] * len(cols) for _ in ids]
    ranges: list[tuple[float, float]] = []
    for ci, col in enumerate(cols):
        raw = [data.value(r, col) for r in ids]
        nums = [_num(v) for v in raw]
        if all(n is not None for n, v in zip(nums, raw, strict=True) if v is not None) and any(n is not None for n in nums):
            vals = [n for n in nums if n is not None]
            lo, hi = min(vals), max(vals)
            ranges.append((lo, hi))
            for ri, n in enumerate(nums):
                if n is not None:
                    norm[ri][ci] = 0.5 if hi == lo else (n - lo) / (hi - lo)
        else:
            cats = sorted({str(v) for v in raw if v is not None})
            ranges.append((0.0, float(max(0, len(cats) - 1))))
            for ri, v in enumerate(raw):
                if v is not None:
                    norm[ri][ci] = 0.5 if len(cats) < 2 else cats.index(str(v)) / (len(cats) - 1)
    return norm, ranges


def svg_parallel(names: list[str], cols: list[str], norm: list[list[float | None]], ranges: list[tuple[float, float]]) -> str:
    w, h, mt, mb, ml, mr = 640, 300, 30, 24, 40, 40
    n = len(cols)
    step = (w - ml - mr) / max(1, n - 1)

    def ax(i: int) -> float:
        return ml + step * i if n > 1 else w / 2

    def yy(v: float) -> float:
        return mt + (h - mt - mb) * (1 - v)

    g = [f'<rect width="{w}" height="{h}" fill="#fff"/>']
    for i, col in enumerate(cols):
        x = ax(i)
        g.append(f'<line x1="{x:.1f}" y1="{mt}" x2="{x:.1f}" y2="{h - mb}" stroke="#a1a1aa"/>')
        g.append(f'<text x="{x:.1f}" y="{mt - 12}" font-size="10" text-anchor="middle" fill="#3f3f46">{_e(col_label(col)[:18])}</text>')
        lo, hi = ranges[i]
        g.append(f'<text x="{x:.1f}" y="{h - mb + 12}" font-size="9" text-anchor="middle" fill="#71717a">{_e(_fmt(lo))}</text>')
        g.append(f'<text x="{x:.1f}" y="{mt - 2}" font-size="9" text-anchor="middle" fill="#71717a">{_e(_fmt(hi))}</text>')
    for ri, row in enumerate(norm):
        pts = " ".join(f"{ax(ci):.1f},{yy(v):.1f}" for ci, v in enumerate(row) if v is not None)
        if pts.count(",") >= 2:
            g.append(f'<polyline points="{pts}" fill="none" stroke="{PALETTE[ri % len(PALETTE)]}" stroke-width="1.6" stroke-opacity="0.85"/>')
    return f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" role="img">{"".join(g)}</svg>'


def _table_html(headers: list[str], rows: list[list[str]], diff_cols: set[int] | None = None) -> str:
    head = "".join(f"<th>{_e(x)}</th>" for x in headers)
    body = []
    for r in rows:
        cells = "".join(
            f'<td class="diff">{_e(c)}</td>' if diff_cols and i in diff_cols else f"<td>{_e(c)}</td>"
            for i, c in enumerate(r)
        )
        body.append(f"<tr>{cells}</tr>")
    return f'<div class="wrap"><table><thead><tr>{head}</tr></thead><tbody>{"".join(body)}</tbody></table></div>'


def block_html(data: Data, b: dict[str, Any]) -> str:
    """One block as HTML; a block that fails shows a note instead of breaking the export."""
    t = data.t
    try:
        kind = b["type"]
        if kind == "markdown":
            return f'<div class="blk">{markdown_html(b["text"])}</div>'
        ids = data.readable(b["run_ids"])
        miss = data.missing(b["run_ids"])
        note = f'<p class="note">{miss} {_e(t["missing"])}</p>' if miss else ""
        if not b["run_ids"]:
            return f'<div class="blk"><p class="note">{_e(t["no_runs"])}</p></div>'
        if kind == "chart":
            if not b["metric"]:
                return f'<div class="blk"><p class="note">{_e(t["no_metric"])}</p></div>'
            items = series(data, b)
            if not items:
                return f'<div class="blk"><h3>{_e(b["metric"])}</h3><p class="note">{_e(t["no_data"])}</p>{note}</div>'
            xl = "time (s)" if b["x"] == "time" else "step"
            return (
                f'<div class="blk"><h3>{_e(b["metric"])}</h3>'
                f'{svg_lines(items, log_y=bool(b["log_y"]), xlabel=xl)}{_legend([n for n, _ in items])}{note}</div>'
            )
        if kind == "table":
            if not b["columns"]:
                return f'<div class="blk"><p class="note">{_e(t["no_cols"])}</p></div>'
            rows = [[data.names[r]] + [_fmt(data.value(r, c)) for c in b["columns"]] for r in ids]
            return f'<div class="blk">{_table_html([t["run"]] + [col_label(c) for c in b["columns"]], rows)}{note}</div>'
        if kind == "params_diff":
            rows, same = diff_rows(data, ids)
            if not rows:
                return f'<div class="blk"><p class="note">{_e(t["no_diff"])}</p>{note}</div>'
            body = [[k, *v] for k, v in rows]
            tbl = _table_html(["param"] + [data.names[r] for r in ids], body, set(range(1, len(ids) + 1)))
            extra = f'<p class="note">{same} {_e(t["same"])}</p>' if same else ""
            return f'<div class="blk">{tbl}{extra}{note}</div>'
        if kind == "scatter":
            if not b["x"] or not b["y"]:
                return f'<div class="blk"><p class="note">{_e(t["no_cols"])}</p></div>'
            pts = []
            for r in ids:
                x, y = _num(data.value(r, b["x"])), _num(data.value(r, b["y"]))
                if x is not None and y is not None:
                    pts.append((data.names[r], x, y))
            if not pts:
                return f'<div class="blk"><p class="note">{_e(t["no_data"])}</p>{note}</div>'
            return (
                f'<div class="blk">{svg_scatter(pts, col_label(b["x"]), col_label(b["y"]))}'
                f'{_legend([p[0] for p in pts])}{note}</div>'
            )
        if kind == "parallel":
            if len(b["columns"]) < 2:
                return f'<div class="blk"><p class="note">{_e(t["no_cols"])}</p></div>'
            norm, rng = parallel_axes(data, ids, b["columns"])
            return (
                f'<div class="blk">{svg_parallel([data.names[r] for r in ids], b["columns"], norm, rng)}'
                f'{_legend([data.names[r] for r in ids])}{note}</div>'
            )
    except Exception:  # noqa: BLE001 - one bad block must not fail the export
        return f'<div class="blk"><p class="note">{_e(t["no_data"])}</p></div>'
    return ""


def render_html(
    db: Session, user: Any, title: str, version: int, when: datetime | None, content: dict[str, Any], lang: str = "en"
) -> str:
    blocks = content.get("blocks", [])
    data = Data(db, user, blocks, lang)
    stamp = (svc.utc(when) or _now()).strftime("%Y-%m-%d %H:%M UTC")
    body = NL.join(block_html(data, b) for b in blocks)
    return (
        "<!DOCTYPE html>" + NL + f'<html lang="{_e(lang)}"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        f"<title>{_e(title)}</title><style>{_CSS}</style></head><body><main>"
        f'<h1>{_e(title)}</h1><div class="meta">{_e(data.t["version"])} {version} &middot; {_e(stamp)}</div>'
        f"{body}<footer>mymlflow</footer></main></body></html>"
    )


# ------------------------------------------------------------------ PDF


def render_pdf(
    db: Session, user: Any, title: str, version: int, when: datetime | None, content: dict[str, Any], lang: str = "en"
) -> bytes:
    from pycaret_server.model_report import pdfdoc

    class _Doc(pdfdoc.Document):
        def _new_page(self) -> bool:
            if len(self.pages) >= 80:
                self.truncated = True
                return False
            self.pages.append(pdfdoc._Page())
            self.y = pdfdoc.PAGE_H - pdfdoc.MARGIN
            return True

    blocks = content.get("blocks", [])
    data = Data(db, user, blocks, lang)
    stamp = (svc.utc(when) or _now()).strftime("%Y-%m-%d %H:%M UTC")
    doc = _Doc(title=title, brand="mymlflow", footer_note="mymlflow", page_label=data.t["page"])
    doc.title_block(title, f"{data.t['version']} {version} - {stamp}")
    for b in blocks:
        if doc.truncated:
            break
        try:
            _pdf_block(doc, data, b)
        except Exception:  # noqa: BLE001
            doc.note(data.t["no_data"])
    return doc.render()


def _pdf_block(doc: Any, data: Data, b: dict[str, Any]) -> None:
    t = data.t
    kind = b["type"]
    if kind == "markdown":
        for k, val in markdown_blocks(b["text"]):
            if k == "h":
                doc.heading(plain_inline(val[1]))
            elif k == "p":
                doc.paragraph(plain_inline(val))
            elif k in ("ul", "ol"):
                doc.bullets([plain_inline(x) for x in val])
            else:
                doc.paragraph(val, size=8.5)
        return
    if not b["run_ids"]:
        doc.note(t["no_runs"])
        return
    ids = data.readable(b["run_ids"])
    miss = data.missing(b["run_ids"])
    if kind == "chart":
        if not b["metric"]:
            doc.note(t["no_metric"])
            return
        doc.heading(b["metric"])
        items = series(data, b)
        if items:
            _pdf_chart(doc, items, bool(b["log_y"]))
        else:
            doc.note(t["no_data"])
    elif kind == "table":
        if not b["columns"]:
            doc.note(t["no_cols"])
            return
        _pdf_table(doc, t["run"], b["columns"], [(data.names[r], [_fmt(data.value(r, c)) for c in b["columns"]]) for r in ids])
    elif kind == "params_diff":
        rows, same = diff_rows(data, ids)
        if not rows:
            doc.note(t["no_diff"])
        else:
            _pdf_table(doc, "param", [data.names[r] for r in ids], [(k, v) for k, v in rows], plain_headers=True)
            if same:
                doc.note(f"{same} {t['same']}")
    elif kind == "scatter":
        if not b["x"] or not b["y"]:
            doc.note(t["no_cols"])
            return
        cols = [b["x"], b["y"]]
        _pdf_table(doc, t["run"], cols, [(data.names[r], [_fmt(data.value(r, c)) for c in cols]) for r in ids])
    elif kind == "parallel":
        if len(b["columns"]) < 2:
            doc.note(t["no_cols"])
            return
        cols = b["columns"]
        _pdf_table(doc, t["run"], cols, [(data.names[r], [_fmt(data.value(r, c)) for c in cols]) for r in ids])
    if miss:
        doc.note(f"{miss} {t['missing']}")


def _pdf_chart(doc: Any, items: list[tuple[str, list[tuple[float, float]]]], log_y: bool) -> None:
    from pycaret_server.model_report import pdfdoc

    height = 130.0
    if not doc._room(height + 40):
        return
    c = doc._c
    left, w = pdfdoc.MARGIN + 4, pdfdoc.CONTENT_W - 8
    base = doc.y - height
    xs = [p[0] for _, ln in items for p in ln]
    ys = [(math.log10(p[1]) if log_y else p[1]) for _, ln in items for p in ln]
    x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
    if x1 == x0:
        x1 = x0 + 1
    if y1 == y0:
        y0, y1 = y0 - 0.5, y1 + 0.5
    c.fill_color("#fafafa")
    c.rect(left, base, w, height)
    c.stroke_color(pdfdoc.RULE)
    c.line(left, base, left + w, base, 0.6)
    for frac in (0.25, 0.5, 0.75):
        c.line(left, base + height * frac, left + w, base + height * frac, 0.3)
    for i, (_n, ln) in enumerate(items):
        c.stroke_color(PALETTE[i % len(PALETTE)])
        pts = [
            (
                left + w * (x - x0) / (x1 - x0),
                base + height * (((math.log10(y) if log_y else y) - y0) / (y1 - y0)),
            )
            for x, y in ln
        ]
        for (ax, ay), (bx, by) in zip(pts, pts[1:], strict=False):
            c.line(ax, ay, bx, by, 1.3)
    lo, hi = (10**y0 if log_y else y0), (10**y1 if log_y else y1)
    doc.y = base - 11
    c.text(left, doc.y - 6, f"{_fmt(lo)} .. {_fmt(hi)}   x: {_fmt(x0)} .. {_fmt(x1)}", "F1", 8, pdfdoc.INK6)
    doc.y -= 13
    x = left
    for i, (name, _ln) in enumerate(items):
        label = name[:24]
        wd = 28 + pdfdoc.text_width(label, "F1", 8)
        if x + wd > left + w:
            x = left
            doc.y -= 11
        c.stroke_color(PALETTE[i % len(PALETTE)])
        c.line(x, doc.y - 4, x + 14, doc.y - 4, 2)
        c.text(x + 18, doc.y - 7, label, "F1", 8, pdfdoc.INK6)
        x += wd
    doc.y -= 18


def _pdf_table(
    doc: Any,
    first: str,
    cols: list[str],
    rows: list[tuple[str, list[str]]],
    *,
    plain_headers: bool = False,
) -> None:
    """Table in groups of up to 5 value columns so every cell stays readable."""
    from pycaret_server.model_report import pdfdoc

    size = 8.5
    per = 5
    for start in range(0, max(1, len(cols)), per):
        group = list(range(start, min(len(cols), start + per)))
        n = len(group) + 1
        cw = pdfdoc.CONTENT_W / n

        def cell(text: str, i: int, font: str, color: str) -> None:
            line = pdfdoc.wrap(str(text), font, size, cw - 6)[0] if str(text) else ""
            doc._c.text(pdfdoc.MARGIN + cw * i + 2, doc.y - size, line, font, size, color)

        if not doc._room(size * 2 + 14):
            return
        cell(first, 0, "F2", pdfdoc.INK9)
        for j, ci in enumerate(group, start=1):
            cell(cols[ci] if plain_headers else col_label(cols[ci]), j, "F2", pdfdoc.INK9)
        doc._c.stroke_color(pdfdoc.RULE)
        doc._c.line(pdfdoc.MARGIN, doc.y - size - 3, pdfdoc.PAGE_W - pdfdoc.MARGIN, doc.y - size - 3, 0.6)
        doc.y -= size + 7
        for name, vals in rows:
            if not doc._room(size + 6):
                return
            cell(name, 0, "F1", pdfdoc.INK9)
            for j, ci in enumerate(group, start=1):
                cell(vals[ci] if ci < len(vals) else "", j, "F1", pdfdoc.INK9)
            doc.y -= size + 4
        doc.y -= 8
