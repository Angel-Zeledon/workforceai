"""Logged tables of a run: parse a file into columns and rows, then filter, sort and page it.

Accepted shapes (by content, the file name only picks the CSV delimiter): CSV / TSV; a JSON object
``{"columns": [...], "data": [[...], ...]}`` (what table-logging calls of tracking clients write); a JSON
array of objects; JSON lines. A cell is a JSON scalar, or an object that points at a media file of the
run (``{"type": "image", "filepath": "images/x.png"}``), which the UI draws as a thumbnail.
Everything is read from at most ``tracking_max_table_preview_bytes`` of the file, in memory, and no
cell is ever evaluated.
"""

from __future__ import annotations

import csv
import io
import json
from typing import Any

from fastapi import status

from pycaret_server.errors import ApiError

MAX_COLUMNS = 100
MAX_ROWS = 100_000
OPS = ("eq", "ne", "gt", "ge", "lt", "le", "contains")
Row = list[Any]


def _bad(code: str, message: str, **params: Any) -> ApiError:
    return ApiError(status.HTTP_422_UNPROCESSABLE_CONTENT, code, message, **params)


def _cell(v: Any) -> Any:
    if v is None or isinstance(v, (bool, int, float, str)):
        return v
    if isinstance(v, dict) and isinstance(v.get("filepath") or v.get("path"), str):
        return {"type": str(v.get("type") or "file")[:16], "filepath": str(v.get("filepath") or v.get("path"))[:512]}
    text = json.dumps(v, default=str)
    return text[:500]


def parse_table(name: str, data: bytes) -> tuple[list[str], list[Row]]:
    """``(columns, rows)`` of a table file, or a coded 422 when it is not one."""
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise _bad("tracking_table_invalid", "the file is not a text table") from exc
    lower = name.lower()
    stripped = text.lstrip()
    if lower.endswith((".csv", ".tsv")) and not stripped.startswith(("{", "[")):
        return _delimited(text, "\t" if lower.endswith(".tsv") else ",")
    if lower.endswith((".jsonl", ".ndjson")):
        try:
            objs = [json.loads(line) for line in text.splitlines() if line.strip()]
        except ValueError as exc:
            raise _bad("tracking_table_invalid", "the file is not valid JSON lines") from exc
        return _from_objects(objs)
    try:
        doc = json.loads(text)
    except ValueError as exc:
        raise _bad("tracking_table_invalid", "the file is not valid JSON") from exc
    if isinstance(doc, dict) and isinstance(doc.get("columns"), list) and isinstance(doc.get("data"), list):
        cols = [str(c)[:200] for c in doc["columns"][:MAX_COLUMNS]]
        rows = [
            [_cell(v) for v in (r if isinstance(r, list) else [])[: len(cols)]]
            for r in doc["data"][:MAX_ROWS]
        ]
        return cols, [r + [None] * (len(cols) - len(r)) for r in rows]
    if isinstance(doc, list) and doc and all(isinstance(o, dict) for o in doc):
        return _from_objects(doc)
    raise _bad("tracking_table_invalid", "the file does not hold a table")


def _delimited(text: str, delimiter: str) -> tuple[list[str], list[Row]]:
    reader = csv.reader(io.StringIO(text), delimiter=delimiter)
    rows: list[Row] = []
    cols: list[str] = []
    try:
        for i, r in enumerate(reader):
            if i == 0:
                cols = [c[:200] for c in r[:MAX_COLUMNS]]
                continue
            if len(rows) >= MAX_ROWS:
                break
            r = r[: len(cols)]
            rows.append(r + [None] * (len(cols) - len(r)))
    except csv.Error as exc:
        raise _bad("tracking_table_invalid", "the file is not a valid CSV") from exc
    if not cols:
        raise _bad("tracking_table_invalid", "the file has no header row")
    return cols, rows


def _from_objects(objs: list[Any]) -> tuple[list[str], list[Row]]:
    cols: list[str] = []
    for o in objs[:1000]:
        if not isinstance(o, dict):
            raise _bad("tracking_table_invalid", "every row must be an object")
        for k in o:
            if str(k) not in cols and len(cols) < MAX_COLUMNS:
                cols.append(str(k)[:200])
    rows = [[_cell(o.get(c)) for c in cols] for o in objs[:MAX_ROWS] if isinstance(o, dict)]
    return cols, rows


def _num(v: Any) -> float | None:
    if isinstance(v, bool) or v is None:
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _text(v: Any) -> str:
    if isinstance(v, dict):
        return str(v.get("filepath", ""))
    return "" if v is None else str(v)


def parse_where(items: list[str], columns: list[str]) -> list[tuple[int, str, str]]:
    """``column:op:value`` strings into ``(column index, op, value)``."""
    out: list[tuple[int, str, str]] = []
    for item in items[:10]:
        col, _, rest = item.partition(":")
        op, _, value = rest.partition(":")
        if col not in columns or op not in OPS:
            raise _bad("tracking_table_filter_invalid", "a filter is column:op:value with op in eq ne gt ge lt le contains", ops=list(OPS))
        out.append((columns.index(col), op, value))
    return out


def _passes(v: Any, op: str, value: str) -> bool:
    if op == "contains":
        return value.lower() in _text(v).lower()
    a, b = _num(v), _num(value)
    if a is not None and b is not None:
        left, right = a, b
    else:
        left, right = _text(v), value  # type: ignore[assignment]
    if op == "eq":
        return left == right
    if op == "ne":
        return left != right
    if op == "gt":
        return left > right
    if op == "ge":
        return left >= right
    if op == "lt":
        return left < right
    return left <= right


def query(
    columns: list[str],
    rows: list[Row],
    *,
    q: str | None = None,
    where: list[tuple[int, str, str]] | None = None,
    sort: str | None = None,
    desc: bool = False,
    offset: int = 0,
    limit: int = 50,
) -> dict[str, Any]:
    """A page of the rows that match the text search and the column filters, sorted."""
    sel = rows
    if q:
        needle = q.lower()
        sel = [r for r in sel if any(needle in _text(v).lower() for v in r)]
    for idx, op, value in where or []:
        sel = [r for r in sel if _passes(r[idx], op, value)]
    if sort:
        if sort not in columns:
            raise _bad("tracking_table_filter_invalid", "unknown sort column", ops=list(OPS))
        i = columns.index(sort)
        nums = [_num(r[i]) for r in sel]
        present = [n for n in nums if n is not None]
        if present and len(present) == len([r for r in sel if r[i] not in (None, "")]):
            have = sorted(((n, r) for n, r in zip(nums, sel, strict=True) if n is not None), key=lambda p: p[0], reverse=desc)
            sel = [r for _n, r in have] + [r for n, r in zip(nums, sel, strict=True) if n is None]
        else:
            sel = sorted(sel, key=lambda r: _text(r[i]).lower(), reverse=desc)
    return {
        "columns": columns,
        "rows": sel[offset : offset + limit],
        "total": len(rows),
        "matched": len(sel),
        "offset": offset,
    }
