"""Pure parts of data labeling: schema and label validation, consensus, agreement.

Nothing here touches the database or the network. Labels are plain JSON:

* ``classification``  ``"spam"``
* ``multilabel``      ``["billing", "urgent"]`` (sorted, unique; ``[]`` = none apply)
* ``spans``           ``[{"start": 0, "end": 5, "label": "PERSON"}]`` (characters of the text)
* ``boxes``           ``[{"x": .1, "y": .2, "w": .3, "h": .3, "label": "cat"}]`` (0..1 of the image)
"""

from __future__ import annotations

import math
import re
from collections import Counter
from itertools import combinations
from typing import Any

MODALITIES = ("tabular", "text", "image")
TASKS = ("classification", "multilabel", "spans", "boxes")
#: Which tasks each kind of data supports.
TASKS_BY_MODALITY = {
    "tabular": ("classification", "multilabel"),
    "text": ("classification", "multilabel", "spans"),
    "image": ("classification", "multilabel", "boxes"),
}
CONSENSUS_RULES = ("unanimous", "majority")
MIN_LABELS, MAX_LABELS = 2, 60
MAX_LABEL_CHARS = 60
MAX_INSTRUCTION_CHARS = 4000
MAX_ANNOTATORS_PER_ITEM = 5
MAX_SPANS = 200
MAX_BOXES = 100
MAX_TEXT_CHARS = 4000
MAX_DISPLAY_COLUMNS = 12
MAX_CELL_CHARS = 300
BOX_IOU = 0.5
_COLOR = re.compile(r"^#[0-9a-fA-F]{6}$")


class LabelingError(ValueError):
    """A request the user must fix. ``code`` is the stable API error code."""

    def __init__(self, code: str, message: str, **params: Any) -> None:
        super().__init__(message)
        self.code = code
        self.params = params


# ------------------------------------------------------------------- schema


def normalize_schema(raw: dict[str, Any] | None, task: str) -> dict[str, Any]:
    """The validated label list (names, colors, keyboard keys) and instructions."""
    raw = raw or {}
    labels_in = raw.get("labels")
    if not isinstance(labels_in, list):
        raise LabelingError("labeling_labels_needed", "list the labels people can choose")
    labels: list[dict[str, Any]] = []
    seen: set[str] = set()
    keys: set[str] = set()
    for i, item in enumerate(labels_in):
        entry = {"name": item} if isinstance(item, str) else item
        if not isinstance(entry, dict):
            raise LabelingError("labeling_label_invalid", "each label needs a name")
        name = re.sub(r"\s+", " ", str(entry.get("name") or "")).strip()
        if not name or len(name) > MAX_LABEL_CHARS or any(ord(c) < 32 for c in name):
            raise LabelingError("labeling_label_invalid", "each label needs a name of 1-60 characters")
        if name.lower() in seen:
            raise LabelingError("labeling_label_duplicate", f"the label {name!r} is listed twice", label=name)
        seen.add(name.lower())
        color = entry.get("color")
        color = color if isinstance(color, str) and _COLOR.match(color) else None
        key = str(entry.get("key") or "").strip().lower()[:1]
        if key and (not key.isalnum() or key in keys):
            key = ""
        if not key and i < 9 and str(i + 1) not in keys:
            key = str(i + 1)
        if key:
            keys.add(key)
        labels.append({"name": name, "color": color, "key": key or None})
    if len(labels) < MIN_LABELS or len(labels) > MAX_LABELS:
        raise LabelingError(
            "labeling_label_count",
            f"use between {MIN_LABELS} and {MAX_LABELS} labels",
            min=MIN_LABELS,
            max=MAX_LABELS,
        )
    instructions = str(raw.get("instructions") or "").strip()
    if len(instructions) > MAX_INSTRUCTION_CHARS:
        raise LabelingError(
            "labeling_instructions_too_long",
            f"the instructions are limited to {MAX_INSTRUCTION_CHARS} characters",
            max=MAX_INSTRUCTION_CHARS,
        )
    if task not in TASKS:
        raise LabelingError("labeling_task_invalid", f"unknown task {task!r}", task=task)
    return {"labels": labels, "instructions": instructions}


def label_names(schema: dict[str, Any]) -> list[str]:
    return [str(x["name"]) for x in schema.get("labels", [])]


# ------------------------------------------------------------------- labels


def _bad(msg: str = "that answer does not fit this project") -> LabelingError:
    return LabelingError("labeling_label_not_allowed", msg)


def clean_label(task: str, raw: Any, names: list[str], *, text_len: int | None = None) -> Any:
    """The canonical form of an answer, or a ``LabelingError``."""
    allowed = set(names)
    if task == "classification":
        if not isinstance(raw, str) or raw not in allowed:
            raise _bad()
        return raw
    if task == "multilabel":
        if not isinstance(raw, list) or not all(isinstance(x, str) and x in allowed for x in raw):
            raise _bad()
        return sorted(set(raw))
    if task == "spans":
        if not isinstance(raw, list) or len(raw) > MAX_SPANS:
            raise _bad()
        spans: list[dict[str, Any]] = []
        for s in raw:
            if not isinstance(s, dict) or s.get("label") not in allowed:
                raise _bad()
            a, b = s.get("start"), s.get("end")
            if not (isinstance(a, int) and isinstance(b, int)) or isinstance(a, bool) or isinstance(b, bool):
                raise _bad()
            if a < 0 or b <= a or (text_len is not None and b > text_len):
                raise LabelingError("labeling_span_invalid", "a span must lie inside the text")
            spans.append({"start": a, "end": b, "label": s["label"]})
        spans.sort(key=lambda s: (s["start"], s["end"], s["label"]))
        for p, q in zip(spans, spans[1:], strict=False):
            if q["start"] < p["end"]:
                raise LabelingError("labeling_span_overlap", "spans must not overlap")
        return spans
    if task == "boxes":
        if not isinstance(raw, list) or len(raw) > MAX_BOXES:
            raise _bad()
        boxes: list[dict[str, Any]] = []
        for b in raw:
            if not isinstance(b, dict) or b.get("label") not in allowed:
                raise _bad()
            try:
                x, y, w, h = (float(b[k]) for k in ("x", "y", "w", "h"))
            except (KeyError, TypeError, ValueError) as exc:
                raise LabelingError("labeling_box_invalid", "a box must lie inside the image") from exc
            if not all(math.isfinite(v) for v in (x, y, w, h)) or x < 0 or y < 0 or w <= 0 or h <= 0 \
                    or x + w > 1.0001 or y + h > 1.0001:
                raise LabelingError("labeling_box_invalid", "a box must lie inside the image")
            boxes.append({"x": round(x, 4), "y": round(y, 4), "w": round(w, 4), "h": round(h, 4), "label": b["label"]})
        boxes.sort(key=lambda b: (b["label"], b["y"], b["x"]))
        return boxes
    raise LabelingError("labeling_task_invalid", f"unknown task {task!r}", task=task)


def label_text(task: str, label: Any) -> str:
    """A flat text of an answer, for CSV cells and the review table."""
    import json

    if label is None:
        return ""
    if task == "classification":
        return str(label)
    if task == "multilabel":
        return "|".join(label)
    return json.dumps(label, separators=(",", ":"), ensure_ascii=False)


# ---------------------------------------------------------------- agreement


def _iou(a: dict[str, Any], b: dict[str, Any]) -> float:
    ix = max(0.0, min(a["x"] + a["w"], b["x"] + b["w"]) - max(a["x"], b["x"]))
    iy = max(0.0, min(a["y"] + a["h"], b["y"] + b["h"]) - max(a["y"], b["y"]))
    inter = ix * iy
    union = a["w"] * a["h"] + b["w"] * b["h"] - inter
    return inter / union if union > 0 else 0.0


def _span_key(s: dict[str, Any]) -> tuple[int, int, str]:
    return (s["start"], s["end"], s["label"])


def _matches(task: str, a: Any, b: Any) -> int:
    """How many objects of ``a`` and ``b`` are the same (spans: exact; boxes: IoU and label)."""
    if task == "spans":
        return len({_span_key(s) for s in a} & {_span_key(s) for s in b})
    used: set[int] = set()
    n = 0
    for p in a:
        best, best_i = 0.0, -1
        for i, q in enumerate(b):
            if i in used or q["label"] != p["label"]:
                continue
            v = _iou(p, q)
            if v > best:
                best, best_i = v, i
        if best >= BOX_IOU:
            used.add(best_i)
            n += 1
    return n


def agree(task: str, a: Any, b: Any) -> bool:
    """True when two answers say the same thing."""
    if task in ("classification", "multilabel"):
        return a == b
    if len(a) != len(b):
        return False
    return _matches(task, a, b) == len(a)


def object_f1(task: str, a: Any, b: Any) -> float:
    """Spans / boxes: how much two answers overlap (1.0 when both are empty)."""
    if not a and not b:
        return 1.0
    if not a or not b:
        return 0.0
    m = _matches(task, a, b)
    return 2 * m / (len(a) + len(b))


def resolve(task: str, answers: list[Any], needed: int, rule: str) -> tuple[str, Any]:
    """``("open", None)`` | ``("agreed", label)`` | ``("conflict", None)`` for the answers so far."""
    n = len(answers)
    if n < max(1, needed):
        return "open", None
    groups: list[list[Any]] = []
    for a in answers:
        for g in groups:
            if agree(task, g[0], a):
                g.append(a)
                break
        else:
            groups.append([a])
    best = max(groups, key=len)
    if len(best) == n or (rule == "majority" and len(best) * 2 > n):
        return "agreed", best[0]
    return "conflict", None


def kappa_band(k: float | None) -> str | None:
    """Landis and Koch's words for a kappa value."""
    if k is None:
        return None
    if k < 0:
        return "poor"
    if k <= 0.2:
        return "slight"
    if k <= 0.4:
        return "fair"
    if k <= 0.6:
        return "moderate"
    if k <= 0.8:
        return "substantial"
    return "almost_perfect"


def cohen_kappa(a: list[Any], b: list[Any]) -> float | None:
    """Cohen's kappa of two raters over the same items; ``None`` when it is undefined."""
    n = len(a)
    if n == 0 or n != len(b):
        return None
    po = sum(1 for x, y in zip(a, b, strict=True) if x == y) / n
    ca, cb = Counter(a), Counter(b)
    pe = sum((ca[c] / n) * (cb[c] / n) for c in set(ca) | set(cb))
    if pe >= 1.0 - 1e-12:
        return None
    return (po - pe) / (1 - pe)


def fleiss_kappa(rows: list[list[Any]]) -> float | None:
    """Fleiss' kappa; each row holds the same number (>= 2) of ratings of one item."""
    if len(rows) < 2:
        return None
    n = len(rows[0])
    if n < 2 or any(len(r) != n for r in rows):
        return None
    cats = sorted({c for r in rows for c in r}, key=str)
    counts = [Counter(r) for r in rows]
    p_i = [(sum(c[k] ** 2 for k in cats) - n) / (n * (n - 1)) for c in counts]
    p_bar = sum(p_i) / len(rows)
    p_j = [sum(c[k] for c in counts) / (len(rows) * n) for k in cats]
    pe = sum(p * p for p in p_j)
    if pe >= 1.0 - 1e-12:
        return None
    return (p_bar - pe) / (1 - pe)


def _r(v: float | None, nd: int = 3) -> float | None:
    return None if v is None else round(float(v), nd)


def agreement_report(
    task: str, per_item: list[list[tuple[str, Any]]], names: list[str], per_item_needed: int
) -> dict[str, Any]:
    """Agreement of the annotators.

    ``per_item`` is, for every item, ``[(user_id, label), ...]`` in the order given. Only items
    with two or more answers count. Percent agreement is the share of annotator pairs that agree;
    kappa is reported for classification and multi-label (per label, averaged); spans and boxes
    report the mean overlap (F1) instead.
    """
    rated = [r for r in per_item if len(r) >= 2]
    out: dict[str, Any] = {
        "items_compared": len(rated),
        "percent_agreement": None,
        "fleiss_kappa": None,
        "cohen_kappa_mean": None,
        "pairs": [],
        "band": None,
        "mean_overlap": None,
    }
    if not rated:
        return out
    pair_hits = pair_total = 0
    overlaps: list[float] = []
    by_pair: dict[tuple[str, str], list[tuple[Any, Any]]] = {}
    for row in rated:
        for (ua, la), (ub, lb) in combinations(row, 2):
            pair_total += 1
            pair_hits += 1 if agree(task, la, lb) else 0
            if task in ("spans", "boxes"):
                overlaps.append(object_f1(task, la, lb))
            key = tuple(sorted((ua, ub)))
            x, y = (la, lb) if ua <= ub else (lb, la)
            by_pair.setdefault(key, []).append((x, y))  # type: ignore[arg-type]
    out["percent_agreement"] = _r(pair_hits / pair_total)
    if task in ("spans", "boxes"):
        out["mean_overlap"] = _r(sum(overlaps) / len(overlaps))
        return out

    def view(label: Any, name: str | None) -> Any:
        if task == "classification":
            return label
        return name in label if name is not None else tuple(label)

    # One binary view per label for multilabel; the label itself for classification.
    views: list[str | None] = [None] if task == "classification" else list(names)
    cohens: list[float] = []
    for (ua, ub), pairs in sorted(by_pair.items()):
        ks = [
            cohen_kappa([view(p[0], v) for p in pairs], [view(p[1], v) for p in pairs]) for v in views
        ]
        ks = [k for k in ks if k is not None]
        k = sum(ks) / len(ks) if ks else None
        out["pairs"].append(
            {"a": ua, "b": ub, "items": len(pairs),
             "percent": _r(sum(1 for x, y in pairs if agree(task, x, y)) / len(pairs)), "kappa": _r(k)}
        )
        if k is not None:
            cohens.append(k)
    if cohens:
        out["cohen_kappa_mean"] = _r(sum(cohens) / len(cohens))
    n = max(2, per_item_needed)
    full = [[lab for _u, lab in r[:n]] for r in rated if len(r) >= n]
    fl: list[float] = []
    for v in views:
        k = fleiss_kappa([[view(x, v) for x in row] for row in full])
        if k is not None:
            fl.append(k)
    if fl:
        out["fleiss_kappa"] = _r(sum(fl) / len(fl))
    best = out["fleiss_kappa"] if out["fleiss_kappa"] is not None else out["cohen_kappa_mean"]
    out["band"] = kappa_band(best)
    return out
