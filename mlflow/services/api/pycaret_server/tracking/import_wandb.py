"""Read the two files a W&B export gives: the runs table (CSV) and history files (JSON).

Stdlib only, with caps on bytes, rows and columns; a bad file is a coded 422.

Runs table heuristic (a table export has no types):

* ``Name`` is the run name (required). ``State`` (finished, failed, crashed, killed,
  running), ``Notes``, ``Tags`` (comma separated), ``Created`` (ISO time or epoch),
  ``Runtime`` (seconds), ``User`` and ``Sweep`` are read as run fields.
* Every other column is a config or summary value. A column whose non-empty cells are
  all finite numbers is a *metric* column (one point at step 0); any other column is a
  *param* (the cell text). Empty cells are skipped.

History files: a JSON array of row objects, or JSON lines. A row has ``_step``,
``_timestamp`` (seconds or milliseconds) and metric keys with numbers. The run a row
belongs to is its ``run`` or ``name`` field, else the file name without extension.
"""

from __future__ import annotations

import csv
import io
import json
import math
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from fastapi import status

from pycaret_server.errors import ApiError

MAX_COLUMNS = 1000
MAX_HISTORY_ROWS = 500_000
_RESERVED = {"name", "state", "notes", "tags", "created", "runtime", "user", "sweep"}
_ROW_KEYS = {"run", "name"}
_STATE = {
    "finished": "succeeded",
    "success": "succeeded",
    "succeeded": "succeeded",
    "failed": "failed",
    "crashed": "failed",
    "killed": "cancelled",
    "cancelled": "cancelled",
    "canceled": "cancelled",
    "running": "failed",
}


@dataclass
class WandbRun:
    name: str
    state: str = "succeeded"
    still_running: bool = False
    created_ms: int | None = None
    runtime_s: float | None = None
    notes: str | None = None
    tags: dict[str, str] = field(default_factory=dict)
    params: dict[str, str] = field(default_factory=dict)
    summary: dict[str, float] = field(default_factory=dict)
    history: list[dict[str, Any]] = field(default_factory=list)


def _csv_error(reason: str) -> ApiError:
    return ApiError(
        status.HTTP_422_UNPROCESSABLE_CONTENT,
        "tracking_import_csv_invalid",
        f"the runs table cannot be read: {reason}",
        reason=reason,
    )


def _hist_error(file: str, reason: str) -> ApiError:
    return ApiError(
        status.HTTP_422_UNPROCESSABLE_CONTENT,
        "tracking_import_history_invalid",
        f"the history file {file} cannot be read: {reason}",
        file=file[:120],
        reason=reason,
    )


def _too_many(max_rows: int) -> ApiError:
    return ApiError(
        status.HTTP_422_UNPROCESSABLE_CONTENT,
        "tracking_import_too_many_rows",
        f"the files hold more than {max_rows} rows",
        max=max_rows,
    )


def number(text: Any) -> float | None:
    """A finite float from a cell, else None (booleans and nan / inf are not numbers)."""
    if isinstance(text, bool):
        return None
    if isinstance(text, (int, float)):
        value = float(text)
    elif isinstance(text, str):
        t = text.strip()
        if not t or len(t) > 64 or t.lower() in {"nan", "inf", "-inf", "+inf", "infinity", "-infinity"}:
            return None
        try:
            value = float(t)
        except ValueError:
            return None
    else:
        return None
    return value if math.isfinite(value) else None


def _time_ms(text: str) -> int | None:
    t = text.strip()
    if not t:
        return None
    n = number(t)
    if n is not None:
        return int(n if n > 1e11 else n * 1000) if n > 0 else None
    try:
        dt = datetime.fromisoformat(t.replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return int(dt.timestamp() * 1000)


def parse_runs_csv(data: bytes, *, max_rows: int) -> list[WandbRun]:
    """Runs of a runs-table export (see the module docstring for the column heuristic)."""
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise _csv_error("the file is not UTF-8 text") from exc
    if "\x00" in text:
        raise _csv_error("the file is not text")
    try:
        reader = csv.reader(io.StringIO(text))
        header = next(reader, None)
        if not header or not any(h.strip() for h in header):
            raise _csv_error("the file is empty")
        if len(header) > MAX_COLUMNS:
            raise _csv_error(f"more than {MAX_COLUMNS} columns")
        names = [h.strip() for h in header]
        lower = [n.lower() for n in names]
        if "name" not in lower:
            raise _csv_error("there is no Name column")
        rows: list[list[str]] = []
        for row in reader:
            if not any(c.strip() for c in row):
                continue
            if len(rows) >= max_rows:
                raise _too_many(max_rows)
            rows.append(row)
    except csv.Error as exc:
        raise _csv_error("the file is not a valid CSV table") from exc
    if not rows:
        raise _csv_error("there are no runs in the file")

    idx = {n: i for i, n in enumerate(lower) if n in _RESERVED and n not in {}}
    value_cols: list[int] = [i for i, n in enumerate(lower) if n not in _RESERVED and names[i]]
    is_metric: dict[int, bool] = {}
    for i in value_cols:
        cells = [r[i].strip() for r in rows if i < len(r) and r[i].strip()]
        is_metric[i] = bool(cells) and all(number(c) is not None for c in cells)

    def cell(row: list[str], key: str) -> str:
        i = idx.get(key)
        return row[i].strip() if i is not None and i < len(row) else ""

    runs: list[WandbRun] = []
    used: dict[str, int] = {}
    for row in rows:
        name = cell(row, "name")[:200] or f"run {len(runs) + 1}"
        n = used.get(name, 0) + 1
        used[name] = n
        if n > 1:
            name = f"{name} ({n})"
        state = cell(row, "state").lower()
        run = WandbRun(
            name=name,
            state=_STATE.get(state, "succeeded"),
            still_running=state == "running",
            created_ms=_time_ms(cell(row, "created")),
            runtime_s=number(cell(row, "runtime")),
            notes=cell(row, "notes") or None,
        )
        if cell(row, "tags"):
            run.tags["wandb.tags"] = cell(row, "tags")
        if cell(row, "user"):
            run.tags["wandb.user"] = cell(row, "user")
        if cell(row, "sweep"):
            run.tags["wandb.sweep"] = cell(row, "sweep")
        for i in value_cols:
            raw = row[i].strip() if i < len(row) else ""
            if not raw:
                continue
            if is_metric[i]:
                run.summary[names[i]] = float(number(raw) or 0.0)
            else:
                run.params[names[i]] = raw
        runs.append(run)
    return runs


def _rows_of(file: str, data: bytes) -> list[Any]:
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise _hist_error(file, "the file is not UTF-8 text") from exc
    body = text.strip()
    if not body:
        raise _hist_error(file, "the file is empty")
    try:
        parsed = json.loads(body)
    except ValueError:
        parsed = None
        out: list[Any] = []
        for line in body.splitlines():
            if not line.strip():
                continue
            try:
                out.append(json.loads(line))
            except ValueError as exc:
                raise _hist_error(file, "it is neither a JSON array nor JSON lines") from exc
        return out
    if isinstance(parsed, dict):
        inner = parsed.get("history", parsed.get("rows"))
        parsed = inner if isinstance(inner, list) else [parsed]
    if not isinstance(parsed, list):
        raise _hist_error(file, "expected an array of rows")
    return parsed


def parse_history(files: list[tuple[str, bytes]]) -> dict[str, list[dict[str, Any]]]:
    """Metric points per run name: ``{name: [{key, value, step, timestamp}]}`` (timestamp may be None)."""
    out: dict[str, list[dict[str, Any]]] = {}
    total = 0
    for file, data in files:
        stem = file.rsplit("/", 1)[-1]
        for suffix in (".jsonl", ".json", ".history"):
            if stem.lower().endswith(suffix):
                stem = stem[: -len(suffix)]
        rows = _rows_of(file, data)
        total += len(rows)
        if total > MAX_HISTORY_ROWS:
            raise _too_many(MAX_HISTORY_ROWS)
        for pos, row in enumerate(rows):
            if not isinstance(row, dict):
                raise _hist_error(file, f"row {pos + 1} is not an object")
            label = next((row[k] for k in ("run", "name") if isinstance(row.get(k), str) and row[k]), stem)
            step_raw = number(row.get("_step"))
            step = int(step_raw) if step_raw is not None and step_raw >= 0 else pos
            ts_raw = number(row.get("_timestamp"))
            ts = int(ts_raw if ts_raw > 1e11 else ts_raw * 1000) if ts_raw and ts_raw > 0 else None
            points = out.setdefault(str(label)[:200], [])
            for key, value in row.items():
                if key in _ROW_KEYS or key.startswith("_") or len(key) > 250:
                    continue
                v = number(value)
                if v is not None:
                    points.append({"key": key, "value": v, "step": step, "timestamp": ts})
    if not any(out.values()):
        raise _hist_error(files[0][0] if files else "history", "no numeric metrics were found")
    return out
