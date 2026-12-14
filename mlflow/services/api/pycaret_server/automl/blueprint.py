"""Blueprint: a fitted pipeline as a graph of steps with their settings.

Walks the scikit-learn objects of a trained model: a ``Pipeline`` is a chain,
a ``ColumnTransformer`` / ``FeatureUnion`` fans out into parallel branches (with
the columns each branch reads) that merge again, and every leaf becomes a node
with its class, a kind used for the icon (impute, encode, scale, ...) and its
JSON-safe parameters. Read-only; the model is not changed.
"""

from __future__ import annotations

import math
from typing import Any

MAX_NODES = 120
MAX_PARAMS = 40
MAX_TEXT = 200
MAX_COLUMNS = 50

#: Class-name hints for the node kind (checked in order, lowercase substring).
_KIND_HINTS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("resample", ("resampled",)),
    ("impute", ("imput", "missing")),
    ("encode", ("encod", "onehot", "label", "woe")),
    ("scale", ("scaler", "normaliz", "power", "quantiletrans")),
    ("select", ("select", "variancethreshold", "stability", "dropcolumns", "kindfilter")),
    (
        "features",
        (
            "feature",
            "combination",
            "statistic",
            "binning",
            "kbins",
            "lag",
            "tfidf",
            "vectoriz",
            "embedding",
            "pca",
            "svd",
            "date",
            "cyclical",
            "polynomial",
        ),
    ),
)


def node_kind(class_name: str) -> str:
    low = class_name.lower()
    for kind, hints in _KIND_HINTS:
        if any(h in low for h in hints):
            return kind
    return "transform"


def safe_value(value: Any, depth: int = 0) -> Any:
    """A JSON-safe, clipped rendering of one parameter value."""
    if value is None or isinstance(value, bool):
        return value
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else str(value)
    if isinstance(value, str):
        return value[:MAX_TEXT]
    if hasattr(value, "item") and callable(value.item) and getattr(value, "ndim", 1) == 0:
        try:
            return safe_value(value.item(), depth)
        except Exception:  # noqa: BLE001
            pass
    if isinstance(value, (list, tuple)) and depth < 2:
        return [safe_value(v, depth + 1) for v in list(value)[:20]]
    if isinstance(value, dict) and depth < 2:
        return {str(k)[:60]: safe_value(v, depth + 1) for k, v in list(value.items())[:20]}
    if isinstance(value, type):
        return value.__name__
    if callable(value) and hasattr(value, "__name__"):
        return f"<{value.__name__}>"
    name = type(value).__name__
    return f"<{name}>"[:MAX_TEXT]


def params_of(obj: Any) -> dict[str, Any]:
    """Top-level constructor settings of ``obj`` (not of nested estimators)."""
    try:
        raw = obj.get_params(deep=False)
    except Exception:  # noqa: BLE001
        return {}
    out: dict[str, Any] = {}
    for k in sorted(raw)[:MAX_PARAMS]:
        out[str(k)] = safe_value(raw[k])
    return out


def _columns(cols: Any) -> list[str] | None:
    if cols is None or isinstance(cols, slice) or callable(cols):
        return None
    if isinstance(cols, str):
        return [cols]
    try:
        values = list(cols)
    except TypeError:
        return None
    return [str(c) for c in values[:MAX_COLUMNS]]


class _Graph:
    def __init__(self) -> None:
        self.nodes: list[dict[str, Any]] = []
        self.edges: list[dict[str, str]] = []
        self.truncated = False

    def add(self, **node: Any) -> str:
        if len(self.nodes) >= MAX_NODES:
            self.truncated = True
            return self.nodes[-1]["id"]
        nid = f"n{len(self.nodes)}"
        self.nodes.append({"id": nid, **node})
        return nid

    def link(self, sources: list[str], target: str) -> None:
        for s in sources:
            if s != target:
                self.edges.append({"source": s, "target": target})


def _is_pipeline(obj: Any) -> bool:
    return hasattr(obj, "steps") and isinstance(getattr(obj, "steps", None), list)


def _branches(obj: Any) -> list[tuple[str, Any, Any]] | None:
    """``(name, transformer, columns)`` of a ColumnTransformer / FeatureUnion."""
    fitted = getattr(obj, "transformers_", None)
    if isinstance(fitted, list) and fitted:
        return [(str(n), t, c) for n, t, c in fitted]
    declared = getattr(obj, "transformers", None)
    if isinstance(declared, list) and declared and len(declared[0]) == 3:
        return [(str(n), t, c) for n, t, c in declared]
    union = getattr(obj, "transformer_list", None)
    if isinstance(union, list):
        return [(str(n), t, None) for n, t in union]
    return None


#: Wrappers whose inner model is the one that matters to the reader.
_WRAPPERS = ("ResampledClassifier", "CalibratedClassifierCV")


def _inner_estimator(obj: Any) -> Any | None:
    """The model inside a known wrapper (rebalancing, calibration)."""
    if type(obj).__name__ not in _WRAPPERS:
        return None
    for attr in ("estimator_", "estimator"):
        inner = getattr(obj, attr, None)
        if inner is not None and hasattr(inner, "fit") and not isinstance(inner, type):
            return inner
    return None


def _walk(
    g: _Graph, obj: Any, parents: list[str], label: str, *, last: bool, columns: Any = None
) -> list[str]:
    if obj is None or (isinstance(obj, str) and obj in ("passthrough", "drop")):
        if obj == "drop":
            return []
        nid = g.add(kind="passthrough", label=label, cls="passthrough", module="", params={},
                    columns=_columns(columns))
        g.link(parents, nid)
        return [nid]
    if _is_pipeline(obj):
        ends = parents
        steps = [s for s in obj.steps if s[1] is not None]
        for i, (name, step) in enumerate(steps):
            ends = _walk(
                g,
                step,
                ends,
                str(name),
                last=last and i == len(steps) - 1,
                columns=columns if i == 0 else None,
            )
        return ends
    branches = _branches(obj)
    if branches is not None:
        split = g.add(
            kind="split",
            label=label,
            cls=type(obj).__name__,
            module=type(obj).__module__,
            params={},
            columns=_columns(columns),
        )
        g.link(parents, split)
        ends: list[str] = []
        for name, trans, cols in branches:
            ends += _walk(g, trans, [split], name, last=False, columns=cols)
        merge = g.add(kind="merge", label=label, cls="merge", module="", params={}, columns=None)
        g.link(ends or [split], merge)
        return [merge]
    cls = type(obj)
    kind = "model" if last else node_kind(cls.__name__)
    node: dict[str, Any] = {
        "kind": kind,
        "label": label,
        "cls": cls.__name__,
        "module": cls.__module__,
        "params": params_of(obj),
        "columns": _columns(columns),
    }
    inner = _inner_estimator(obj) if last else None
    if inner is not None and _is_pipeline(inner) is False and inner is not obj:
        node["wraps"] = {
            "cls": type(inner).__name__,
            "module": type(inner).__module__,
            "params": params_of(inner),
        }
    nid = g.add(**node)
    g.link(parents, nid)
    return [nid]


def describe(pipeline: Any) -> dict[str, Any]:
    """``{"nodes", "edges", "truncated"}`` of a fitted model.

    The first node is the raw input; the last is the prediction.
    """
    g = _Graph()
    start = g.add(kind="input", label="input", cls="input", module="", params={}, columns=None)
    ends = _walk(g, pipeline, [start], type(pipeline).__name__, last=True)
    end = g.add(kind="output", label="prediction", cls="output", module="", params={}, columns=None)
    g.link(ends, end)
    model = next((n for n in reversed(g.nodes) if n["kind"] == "model"), None)
    return {
        "nodes": g.nodes,
        "edges": g.edges,
        "truncated": g.truncated,
        "model": (
            {
                "cls": (model.get("wraps") or model)["cls"],
                "module": (model.get("wraps") or model)["module"],
                "params": (model.get("wraps") or model)["params"],
                "wrapper": model["cls"] if model.get("wraps") else None,
            }
            if model
            else None
        ),
    }
