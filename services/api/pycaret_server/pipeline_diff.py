"""Structured diff between two versions of a pipeline (pure, no I/O).

``diff_specs`` compares what a saved version holds: steps, recipe variants,
model selection (algorithms, manual parameters, tuning), validation / forecast
settings and the dataset. It returns plain JSON-able dicts that carry ids and
values only; the web renders the plain names. Steps are matched by their
instance id first, then by type (identical settings first, else the only
leftover of that type), so a re-created step reads as "changed", not as a
removal plus an addition.

Size is capped: each list keeps at most ``MAX_ITEMS`` entries, each step or
algorithm at most ``MAX_PARAMS`` parameter changes, and a long value is
clipped to ``MAX_VALUE_CHARS``. ``truncated`` says that something was cut;
``summary`` always holds the true counts.
"""

from __future__ import annotations

import json
from typing import Any

MAX_ITEMS = 200
MAX_PARAMS = 60
MAX_VALUE_CHARS = 300

_MISSING = object()
_TUNING_KEYS = ("method", "n_iter", "folds", "n_trials", "timeout", "strict_grid")
_FORECAST_TASK = "time_series"


class _Ctx:
    def __init__(self) -> None:
        self.truncated = False

    def clip(self, value: Any) -> Any:
        """A value as stored, or a clipped text preview when it is large."""
        try:
            text = json.dumps(value, sort_keys=True, default=str)
        except (TypeError, ValueError):
            text = str(value)
        if len(text) <= MAX_VALUE_CHARS:
            return value
        self.truncated = True
        return text[:MAX_VALUE_CHARS] + "…"

    def cap(self, items: list[Any], limit: int = MAX_ITEMS) -> list[Any]:
        if len(items) > limit:
            self.truncated = True
            return items[:limit]
        return items


def _step(raw: Any) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        return None
    cols = raw.get("columns")
    params = raw.get("params")
    return {
        "id": str(raw.get("id", "")),
        "type": str(raw.get("type", "")),
        "columns": [str(c) for c in cols] if isinstance(cols, list) else [],
        "params": dict(params) if isinstance(params, dict) else {},
        "enabled": raw.get("enabled", True) is not False,
    }


def _steps(raw: Any) -> list[dict[str, Any]]:
    out = []
    for item in raw if isinstance(raw, list) else []:
        s = _step(item)
        if s is not None:
            out.append(s)
    return out


def _signature(s: dict[str, Any]) -> str:
    return json.dumps(
        [s["enabled"], sorted(s["columns"]), s["params"]], sort_keys=True, default=str
    )


def _dict_changes(
    a: dict[str, Any], b: dict[str, Any], ctx: _Ctx, keys: list[str] | None = None
) -> list[dict[str, Any]]:
    """``[{key, kind: added|removed|changed, from, to}]`` for the differing keys."""
    out: list[dict[str, Any]] = []
    for key in keys if keys is not None else sorted(set(a) | set(b), key=str):
        va, vb = a.get(key, _MISSING), b.get(key, _MISSING)
        if va == vb:
            continue
        out.append(
            {
                "key": str(key),
                "kind": "added" if va is _MISSING else "removed" if vb is _MISSING else "changed",
                "from": None if va is _MISSING else ctx.clip(va),
                "to": None if vb is _MISSING else ctx.clip(vb),
            }
        )
    return ctx.cap(out, MAX_PARAMS)


def _brief(s: dict[str, Any], index: int, ctx: _Ctx) -> dict[str, Any]:
    return {
        "id": s["id"],
        "type": s["type"],
        "columns": ctx.cap(list(s["columns"])),
        "params": {k: ctx.clip(v) for k, v in list(s["params"].items())[:MAX_PARAMS]},
        "enabled": s["enabled"],
        "index": index,
    }


def diff_steps(a_raw: Any, b_raw: Any, ctx: _Ctx | None = None) -> dict[str, Any]:
    """Steps added, removed and changed (columns, parameters, on/off)."""
    ctx = ctx or _Ctx()
    a, b = _steps(a_raw), _steps(b_raw)
    b_by_id: dict[str, int] = {}
    for j, s in enumerate(b):
        b_by_id.setdefault(s["id"], j)
    pair: dict[int, int] = {}
    used_b: set[int] = set()
    for i, s in enumerate(a):
        j = b_by_id.get(s["id"])
        if j is not None and j not in used_b and b[j]["type"] == s["type"]:
            pair[i] = j
            used_b.add(j)
    # Second pass: same type, identical settings first, then the lone leftover.
    left_a = [i for i in range(len(a)) if i not in pair]
    left_b = [j for j in range(len(b)) if j not in used_b]
    for typ in {a[i]["type"] for i in left_a}:
        la = [i for i in left_a if a[i]["type"] == typ]
        lb = [j for j in left_b if b[j]["type"] == typ]
        for i in list(la):
            for j in lb:
                if j not in used_b and _signature(a[i]) == _signature(b[j]):
                    pair[i] = j
                    used_b.add(j)
                    la.remove(i)
                    break
        lb = [j for j in lb if j not in used_b]
        if len(la) == 1 and len(lb) == 1:
            pair[la[0]] = lb[0]
            used_b.add(lb[0])

    removed = [_brief(a[i], i + 1, ctx) for i in range(len(a)) if i not in pair]
    added = [_brief(b[j], j + 1, ctx) for j in range(len(b)) if j not in used_b]
    changed: list[dict[str, Any]] = []
    for i, j in sorted(pair.items()):
        sa, sb = a[i], b[j]
        entry: dict[str, Any] = {"id": sb["id"], "type": sb["type"], "index": j + 1}
        if sa["enabled"] != sb["enabled"]:
            entry["enabled"] = {"from": sa["enabled"], "to": sb["enabled"]}
        ca, cb = sa["columns"], sb["columns"]
        if set(ca) != set(cb):
            entry["columns"] = {
                "added": ctx.cap([c for c in cb if c not in set(ca)]),
                "removed": ctx.cap([c for c in ca if c not in set(cb)]),
            }
        params = _dict_changes(sa["params"], sb["params"], ctx)
        if params:
            entry["params"] = params
        if len(entry) > 3:
            changed.append(entry)
    order = [j for _i, j in sorted(pair.items())]
    return {
        "added": ctx.cap(added),
        "removed": ctx.cap(removed),
        "changed": ctx.cap(changed),
        "reordered": order != sorted(order),
        "counts": {"added": len(added), "removed": len(removed), "changed": len(changed)},
    }


def _variants(sel: dict[str, Any]) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for v in sel.get("recipe_variants") or []:
        if isinstance(v, dict) and isinstance(v.get("id"), str):
            out.setdefault(v["id"], v)
    return out


def diff_recipes(a_sel: dict[str, Any], b_sel: dict[str, Any], ctx: _Ctx) -> dict[str, Any]:
    va, vb = _variants(a_sel), _variants(b_sel)
    added = [
        {"id": k, "name": str(v.get("name", k)), "steps": len(_steps(v.get("steps")))}
        for k, v in vb.items()
        if k not in va
    ]
    removed = [
        {"id": k, "name": str(v.get("name", k)), "steps": len(_steps(v.get("steps")))}
        for k, v in va.items()
        if k not in vb
    ]
    changed = []
    for k in va:
        if k not in vb:
            continue
        sd = diff_steps(va[k].get("steps"), vb[k].get("steps"), ctx)
        renamed = str(va[k].get("name", k)) != str(vb[k].get("name", k))
        has_steps = bool(sd["added"] or sd["removed"] or sd["changed"] or sd["reordered"])
        if renamed or has_steps:
            entry: dict[str, Any] = {"id": k, "name": str(vb[k].get("name", k)), "steps": sd}
            if renamed:
                entry["renamed_from"] = str(va[k].get("name", k))
            changed.append(entry)
    return {
        "added": ctx.cap(added),
        "removed": ctx.cap(removed),
        "changed": ctx.cap(changed),
        "counts": {"added": len(added), "removed": len(removed), "changed": len(changed)},
    }


def _entries(sel: dict[str, Any], with_recipes: bool) -> dict[str, dict[str, Any]]:
    """Algorithm entries keyed by id (``id#2`` for a repeated id)."""
    models = sel.get("models")
    raw: list[dict[str, Any]] = []
    if isinstance(models, list) and models:
        raw = [m for m in models if isinstance(m, dict) and m.get("id")]
    else:
        ids: list[Any] = []
        if sel.get("mode") == "compare":
            ids = list(sel.get("include") or [])
        elif sel.get("model_id"):
            ids = [sel["model_id"]]
        raw = [{"id": i, "mode": "auto"} for i in ids if i]
    variants = _variants(sel)
    out: dict[str, dict[str, Any]] = {}
    seen: dict[str, int] = {}
    for m in raw:
        mid = str(m["id"])
        seen[mid] = seen.get(mid, 0) + 1
        key = mid if seen[mid] == 1 else f"{mid}#{seen[mid]}"
        recipe = m.get("recipe") if isinstance(m.get("recipe"), dict) else {}
        mode = recipe.get("mode") if recipe.get("mode") in ("auto", "custom") else "base"
        tuning = m.get("tuning") if isinstance(m.get("tuning"), dict) else None
        if tuning is not None and tuning.get("method", "none") == "none":
            tuning = None
        manual = m.get("mode") == "manual"
        entry: dict[str, Any] = {
            "id": mid,
            "mode": "manual" if manual else "auto",
            "params": dict(m.get("params") or {}) if manual else {},
            "tuning": (
                {k: tuning[k] for k in _TUNING_KEYS if k in tuning} if tuning is not None else None
            ),
        }
        if with_recipes:
            vid = recipe.get("variant_id") if mode == "custom" else None
            entry["recipe"] = {
                "mode": mode,
                "variant_id": vid,
                "name": str(variants[vid].get("name", vid)) if vid in variants else None,
            }
        out[key] = entry
    return out


def diff_models(
    a_sel: dict[str, Any], b_sel: dict[str, Any], ctx: _Ctx, *, with_recipes: bool
) -> dict[str, Any]:
    ea, eb = _entries(a_sel, with_recipes), _entries(b_sel, with_recipes)

    def brief(e: dict[str, Any]) -> dict[str, Any]:
        out = {k: v for k, v in e.items() if k != "params"}
        out["params"] = {k: ctx.clip(v) for k, v in list(e["params"].items())[:MAX_PARAMS]}
        return out

    added = [brief(e) for k, e in eb.items() if k not in ea]
    removed = [brief(e) for k, e in ea.items() if k not in eb]
    changed: list[dict[str, Any]] = []
    for k, x in ea.items():
        y = eb.get(k)
        if y is None:
            continue
        entry: dict[str, Any] = {"id": y["id"]}
        if x["mode"] != y["mode"]:
            entry["mode"] = {"from": x["mode"], "to": y["mode"]}
        params = _dict_changes(x["params"], y["params"], ctx)
        if params:
            entry["params"] = params
        if x["tuning"] != y["tuning"]:
            entry["tuning"] = {
                "from": x["tuning"],
                "to": y["tuning"],
                "changes": _dict_changes(x["tuning"] or {}, y["tuning"] or {}, ctx),
            }
        if with_recipes and x["recipe"] != y["recipe"]:
            entry["recipe"] = {"from": x["recipe"], "to": y["recipe"]}
        if len(entry) > 1:
            changed.append(entry)
    return {
        "added": ctx.cap(added),
        "removed": ctx.cap(removed),
        "changed": ctx.cap(changed),
        "counts": {"added": len(added), "removed": len(removed), "changed": len(changed)},
        "options": _dict_changes(a_sel, b_sel, ctx, keys=["n_select", "sort"]),
    }


def diff_specs(a: dict[str, Any], b: dict[str, Any], *, task: str | None = None) -> dict[str, Any]:
    """Diff two versions given as ``{steps, model_selection, dataset_id, name, target}``.

    ``task == "time_series"``: recipes do not apply to forecasting, so recipe
    variants and per-algorithm recipes are left out.
    """
    ctx = _Ctx()
    forecast = task == _FORECAST_TASK
    a_sel = a.get("model_selection") if isinstance(a.get("model_selection"), dict) else {}
    b_sel = b.get("model_selection") if isinstance(b.get("model_selection"), dict) else {}
    steps = diff_steps(a.get("steps"), b.get("steps"), ctx)
    recipes = (
        {"added": [], "removed": [], "changed": [], "counts": {"added": 0, "removed": 0, "changed": 0}}
        if forecast
        else diff_recipes(a_sel, b_sel, ctx)
    )
    models = diff_models(a_sel, b_sel, ctx, with_recipes=not forecast)

    def block(key: str) -> list[dict[str, Any]]:
        x, y = a_sel.get(key), b_sel.get(key)
        return _dict_changes(x if isinstance(x, dict) else {}, y if isinstance(y, dict) else {}, ctx)

    validation = [] if forecast else block("validation")
    forecast_changes = block("forecast") if forecast else []
    dataset = (
        {"from": a.get("dataset_id"), "to": b.get("dataset_id")}
        if a.get("dataset_id") != b.get("dataset_id")
        else None
    )
    target = (
        {"from": a.get("target"), "to": b.get("target")} if a.get("target") != b.get("target") else None
    )
    name = {"from": a.get("name"), "to": b.get("name")} if a.get("name") != b.get("name") else None
    summary = {
        "steps": steps["counts"],
        "reordered": steps["reordered"],
        "recipes": recipes["counts"],
        "models": models["counts"],
        "options": len(models["options"]),
        "validation": len(validation),
        "forecast": len(forecast_changes),
        "dataset": dataset is not None,
        "target": target is not None,
        "name": name is not None,
    }
    identical = not (
        any(steps["counts"].values())
        or steps["reordered"]
        or any(recipes["counts"].values())
        or any(models["counts"].values())
        or models["options"]
        or validation
        or forecast_changes
        or dataset
        or target
        or name
    )
    return {
        "identical": identical,
        "summary": summary,
        "steps": steps,
        "recipes": recipes,
        "models": models,
        "validation": validation,
        "forecast": forecast_changes,
        "dataset": dataset,
        "target": target,
        "name": name,
        "truncated": ctx.truncated,
    }
