"""The result envelope every tool returns, and the builders for its blocks.

``finish(blocks, metrics, warnings)`` returns a JSON-safe dict (finite numbers, plain lists,
bounded size)::

    {"blocks": [...], "metrics": {"name": float}, "warnings": [L | str]}

Block types: ``table``, ``scalars``, ``plot``, ``heatmap``, ``equation``, ``text``, ``molecule``.
Titles and labels may be a plain string or an ``L(en, es)`` dict.
"""

from __future__ import annotations

import math
from typing import Any

MAX_BLOCKS = 40
MAX_TABLE_ROWS = 5000
MAX_SERIES_POINTS = 20_000
MAX_HEATMAP_CELLS = 40_000
MAX_TEXT = 20_000


def L(en: str, es: str) -> dict[str, str]:
    """A bilingual string."""
    return {"en": en, "es": es}


def num(x: Any) -> Any:
    """A JSON-safe scalar: NumPy types unwrapped, non-finite floats become ``None``."""
    if x is None or isinstance(x, (bool, str)):
        return x
    if hasattr(x, "item") and not isinstance(x, (list, tuple, dict)):
        try:
            x = x.item()
        except (ValueError, TypeError):
            return str(x)
    if isinstance(x, int):
        return x
    if isinstance(x, float):
        return x if math.isfinite(x) else None
    if isinstance(x, complex):
        return str(x)
    return x if isinstance(x, (list, dict)) else str(x)


def clean(v: Any) -> Any:
    """Recursively make ``v`` JSON-safe."""
    if isinstance(v, dict):
        return {str(k): clean(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [clean(x) for x in v]
    if hasattr(v, "tolist") and not isinstance(v, (str, bytes)):
        return clean(v.tolist())
    return num(v)


def table(title: Any, columns: list[Any], rows: list[list[Any]], note: Any = None) -> dict[str, Any]:
    trunc = len(rows) > MAX_TABLE_ROWS
    return {"type": "table", "title": title, "columns": list(columns), "rows": clean(rows[:MAX_TABLE_ROWS]),
            "note": note, "truncated": trunc}


def scalars(title: Any, items: list[tuple[Any, Any] | tuple[Any, Any, str]]) -> dict[str, Any]:
    """``items``: ``(label, value)`` or ``(label, value, unit)``."""
    out = []
    for it in items:
        out.append({"label": it[0], "value": clean(it[1]), "unit": it[2] if len(it) > 2 else None})
    return {"type": "scalars", "title": title, "items": out}


def series(name: Any, x: Any, y: Any, *, kind: str = "line", y_lo: Any = None, y_hi: Any = None) -> dict[str, Any]:
    """One plotted series. ``kind``: ``line``, ``scatter``, ``bar``, ``step``, ``band`` (needs ``y_lo`` / ``y_hi``)."""
    xs, ys = clean(list(x))[:MAX_SERIES_POINTS], clean(list(y))[:MAX_SERIES_POINTS]
    out: dict[str, Any] = {"name": name, "kind": kind, "x": xs, "y": ys}
    if y_lo is not None and y_hi is not None:
        out["y_lo"] = clean(list(y_lo))[:MAX_SERIES_POINTS]
        out["y_hi"] = clean(list(y_hi))[:MAX_SERIES_POINTS]
    return out


def plot(title: Any, series_list: list[dict[str, Any]], *, x_label: Any = "", y_label: Any = "",
         x_log: bool = False, y_log: bool = False) -> dict[str, Any]:
    return {"type": "plot", "title": title, "series": series_list, "x_label": x_label, "y_label": y_label,
            "x_log": x_log, "y_log": y_log}


def heatmap(title: Any, z: Any, x: Any, y: Any, *, x_label: Any = "", y_label: Any = "") -> dict[str, Any]:
    zz = clean(z)
    cells = sum(len(r) for r in zz)
    if cells > MAX_HEATMAP_CELLS:  # thin evenly instead of cutting
        k = int(math.ceil(math.sqrt(cells / MAX_HEATMAP_CELLS)))
        zz = [r[::k] for r in zz[::k]]
        x, y = list(x)[::k], list(y)[::k]
    return {"type": "heatmap", "title": title, "z": zz, "x": clean(list(x)), "y": clean(list(y)),
            "x_label": x_label, "y_label": y_label}


def equation(label: Any, latex: str, mathml: str | None = None) -> dict[str, Any]:
    return {"type": "equation", "label": label, "latex": latex[:MAX_TEXT], "mathml": (mathml or "")[:MAX_TEXT * 4]}


def text(body: Any) -> dict[str, Any]:
    return {"type": "text", "text": body if isinstance(body, dict) else str(body)[:MAX_TEXT]}


def molecule(smiles: str, svg: str | None = None, label: Any = None) -> dict[str, Any]:
    return {"type": "molecule", "smiles": smiles, "svg": (svg or "")[:200_000], "label": label}


def finish(blocks: list[dict[str, Any]], metrics: dict[str, Any] | None = None,
           warnings: list[Any] | None = None) -> dict[str, Any]:
    m: dict[str, float] = {}
    for k, v in (metrics or {}).items():
        v = num(v)
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            m[str(k)[:120]] = float(v)
    return {"blocks": blocks[:MAX_BLOCKS], "metrics": m, "warnings": list(warnings or [])[:20]}
