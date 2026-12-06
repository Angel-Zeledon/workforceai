"""What-if maths: predict one row, its top reasons, a sensitivity line, a bounded search.

Everything here is a pure function of a fitted pipeline and a :class:`Context`
(feature ranges taken from the run's data). No randomness, no storage. The
search visits candidate values in a fixed order and ranks ties by name, so the
same inputs give the same answer (unless the time cap cuts it short, which the
answer says).
"""

from __future__ import annotations

import itertools
import math
import time
from dataclasses import dataclass, field
from typing import Any

from fastapi import status

from pycaret_server.errors import ApiError
from pycaret_server.whatif import columns as cols

SAMPLE_ROWS = 40
MAX_ROW_KEYS = 300
MAX_TEXT = 200
MAX_CHOICES = 30
MAX_REASON_FEATURES = 80
N_REASONS = 5
SENSITIVITY_POINTS = 40
MAX_CHANGE_FEATURES = 3
#: Candidate values per marked feature, by how many are searched together.
GRID = {1: 41, 2: 21, 3: 9}
CHUNK = 1000
CHOICE_COST = 0.5
FEATURE_COST = 0.1
REFINE_TOP = 5
REFINE_POINTS = 16
N_SUGGESTIONS = 3
TASKS = ("classification", "regression")


@dataclass
class Context:
    """What the explorer knows about one model and its data."""

    pipe: Any
    task: str
    target: str
    features: list[str]
    profiles: dict[str, dict[str, Any]]
    reference: dict[str, Any]
    base: Any  # one-row frame keeping the training dtypes
    classes: list[str] | None
    samples: list[dict[str, Any]]
    target_info: dict[str, Any]
    priority: list[str] = field(default_factory=list)


def _clean(v: Any) -> Any:
    """A JSON-safe scalar (NaN and NaT become ``None``)."""
    import numpy as np
    import pandas as pd

    if v is None:
        return None
    if isinstance(v, np.generic):
        v = v.item()
    if isinstance(v, float) and not math.isfinite(v):
        return None
    if isinstance(v, (bool, int, float, str)):
        return v
    try:
        if pd.isna(v):
            return None
    except (TypeError, ValueError):
        pass
    return str(v)


def _profile(name: str, s: Any) -> dict[str, Any]:
    import pandas as pd

    blocked = cols.blocked_reason(name, s)
    out: dict[str, Any] = {"name": name, "blocked": blocked}
    non_null = s.dropna()
    if pd.api.types.is_bool_dtype(s):
        out.update(kind="choice", choices=[False, True], typical=bool(non_null.mode().iloc[0]) if len(non_null) else False)
    elif pd.api.types.is_numeric_dtype(s):
        v = non_null.astype(float)
        if len(v) == 0:
            out.update(kind="other", blocked=blocked or "other")
        else:
            q = v.quantile([0.05, 0.25, 0.5, 0.75, 0.95])
            is_int = bool(pd.api.types.is_integer_dtype(s) or (v == v.round()).all())
            out.update(
                kind="number",
                integer=is_int,
                min=float(v.min()),
                max=float(v.max()),
                p05=float(q.iloc[0]),
                p25=float(q.iloc[1]),
                typical=float(q.iloc[2]),
                p75=float(q.iloc[3]),
                p95=float(q.iloc[4]),
            )
    elif pd.api.types.is_datetime64_any_dtype(s):
        out.update(kind="other", blocked=blocked or "other")
    else:
        counts = non_null.astype(str).value_counts()
        # Ties by name so the order never depends on row order.
        ordered = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
        choices = [k for k, _ in ordered[:MAX_CHOICES]]
        out.update(
            kind="choice",
            choices=choices,
            typical=choices[0] if choices else None,
            more=len(ordered) > MAX_CHOICES,
        )
    out["changeable"] = out.get("blocked") is None
    return out


def build_context(
    *,
    pipe: Any,
    task: str,
    df: Any,
    target: str,
    X_test: Any,
    y_test: Any,
    classes: list[str] | None,
    priority: list[str] | None = None,
) -> Context:
    """Profile the model's inputs from the run's data and pick the sample rows."""
    from pycaret_server.serving import pipeline_input_columns

    X_all = df.drop(columns=[target])
    wanted = pipeline_input_columns(pipe)
    features = [c for c in (wanted or list(X_all.columns)) if c in X_all.columns]
    profiles = {f: _profile(f, X_all[f]) for f in features}
    reference = {f: profiles[f].get("typical") for f in features}
    base = X_all[features].iloc[[0]].copy()
    samples = []
    head = X_test.iloc[:SAMPLE_ROWS]
    y_head = y_test.iloc[:SAMPLE_ROWS]
    for (_, r), actual in zip(head.iterrows(), y_head, strict=False):
        samples.append(
            {"values": {f: _clean(r.get(f)) for f in features}, "actual": _clean(actual)}
        )
    info: dict[str, Any] = {}
    if task == "regression":
        y = df[target].astype(float).dropna()
        if len(y):
            info = {
                "min": float(y.min()),
                "max": float(y.max()),
                "p05": float(y.quantile(0.05)),
                "p95": float(y.quantile(0.95)),
                "mean": float(y.mean()),
            }
    return Context(
        pipe=pipe,
        task=task,
        target=target,
        features=features,
        profiles=profiles,
        reference=reference,
        base=base,
        classes=classes,
        samples=samples,
        target_info=info,
        priority=[p for p in (priority or []) if p in profiles],
    )


def meta(ctx: Context) -> dict[str, Any]:
    return {
        "task": ctx.task,
        "target": ctx.target,
        "classes": ctx.classes,
        "target_info": ctx.target_info,
        "features": [ctx.profiles[f] for f in ctx.features],
        "samples": ctx.samples,
        "limits": {
            "max_change_features": MAX_CHANGE_FEATURES,
            "reasons": N_REASONS,
            "points": SENSITIVITY_POINTS,
        },
    }


# ───────────────────────────────────────────────────────────── rows and scoring


def _bad(feature: str) -> ApiError:
    return ApiError(
        status.HTTP_422_UNPROCESSABLE_CONTENT,
        "whatif_bad_value",
        f"the value for {feature} does not fit this column",
        feature=feature,
    )


def coerce_row(ctx: Context, row: Any) -> dict[str, Any]:
    """The person's row as one value per model input (missing ones take the typical value)."""
    if not isinstance(row, dict) or len(row) > MAX_ROW_KEYS:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "whatif_row_too_large",
            "the row must be an object with at most 300 values",
            max=MAX_ROW_KEYS,
        )
    out = dict(ctx.reference)
    for key, value in row.items():
        if key not in ctx.profiles:
            if key == ctx.target:
                continue
            raise ApiError(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "whatif_unknown_feature",
                f"{key!r} is not an input of this model",
                feature=str(key)[:MAX_TEXT],
            )
        prof = ctx.profiles[key]
        if value is None:
            out[key] = None
        elif prof["kind"] == "number":
            if isinstance(value, bool) or not isinstance(value, (int, float, str)):
                raise _bad(key)
            try:
                num = float(value)
            except ValueError as exc:
                raise _bad(key) from exc
            if not math.isfinite(num):
                raise _bad(key)
            out[key] = int(num) if prof.get("integer") and num == int(num) else num
        elif prof["kind"] == "choice" and prof["choices"] == [False, True]:
            if not isinstance(value, (bool, int, str)):
                raise _bad(key)
            out[key] = value if isinstance(value, bool) else str(value).lower() in ("1", "true")
        else:
            if isinstance(value, (dict, list)) or len(str(value)) > MAX_TEXT:
                raise _bad(key)
            out[key] = value if isinstance(value, (str, int, float, bool)) else str(value)
    return out


def _frame(ctx: Context, rows: list[dict[str, Any]]) -> Any:
    import pandas as pd

    frame = pd.DataFrame(rows, columns=ctx.features)
    for f in ctx.features:
        dtype = ctx.base[f].dtype
        try:
            if pd.api.types.is_bool_dtype(dtype):
                frame[f] = frame[f].astype(bool)
            elif pd.api.types.is_integer_dtype(dtype):
                if not frame[f].isna().any() and (frame[f] == frame[f].round()).all():
                    frame[f] = frame[f].astype(dtype)
                else:
                    frame[f] = frame[f].astype(float)
            elif pd.api.types.is_numeric_dtype(dtype):
                frame[f] = pd.to_numeric(frame[f])
        except (TypeError, ValueError):
            continue
    return frame


@dataclass
class Scored:
    preds: list[Any]
    proba: Any  # ndarray (n, n_classes) or None


def score_rows(ctx: Context, rows: list[dict[str, Any]]) -> Scored:
    import numpy as np

    from pycaret.core.errors import PredictSchemaError
    from pycaret_server.errors import from_exception
    from pycaret_server.serving import conform_input, predict_typed

    frame = _frame(ctx, rows)
    try:
        frame = conform_input(ctx.pipe, frame)
        preds = predict_typed(ctx.pipe, frame)
    except PredictSchemaError as exc:
        raise from_exception(status.HTTP_422_UNPROCESSABLE_CONTENT, exc) from exc
    except Exception as exc:  # noqa: BLE001
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "pipeline_predict_failed_exc",
            f"pipeline.predict failed: {exc}",
            exc=exc,
        ) from exc
    proba = None
    if ctx.task == "classification" and hasattr(ctx.pipe, "predict_proba") and ctx.classes:
        try:
            p = np.asarray(ctx.pipe.predict_proba(frame), dtype=float)
            if p.ndim == 2 and p.shape[1] == len(ctx.classes):
                proba = p
        except Exception:  # noqa: BLE001 - the label alone still answers
            proba = None
    return Scored([_clean(p) for p in list(preds)], proba)


def _label(v: Any) -> str:
    return str(v)


def scores(ctx: Context, s: Scored, cls: str | None) -> list[float]:
    """One number per scored row: P(class) for classification, the value for regression."""
    if ctx.task == "regression":
        return [float(v) if v is not None else math.nan for v in s.preds]
    assert ctx.classes is not None and cls is not None
    if s.proba is not None and cls in ctx.classes:
        j = ctx.classes.index(cls)
        return [float(x) for x in s.proba[:, j]]
    return [1.0 if _label(p) == cls else 0.0 for p in s.preds]


def _probabilities(ctx: Context, s: Scored, i: int) -> dict[str, float] | None:
    if s.proba is None or not ctx.classes:
        return None
    pairs = sorted(zip(ctx.classes, (float(x) for x in s.proba[i]), strict=True), key=lambda kv: -kv[1])
    return dict(pairs[:10])


# ───────────────────────────────────────────────────────── predict + reasons


def predict_row(ctx: Context, row: dict[str, Any]) -> dict[str, Any]:
    """The prediction for ``row`` and the features that move it most."""
    names = list(ctx.features)
    if len(names) > MAX_REASON_FEATURES:
        names = (ctx.priority + [f for f in names if f not in ctx.priority])[:MAX_REASON_FEATURES]
    variants = [row]
    for f in names:
        alt = dict(row)
        alt[f] = ctx.reference.get(f)
        variants.append(alt)
    s = score_rows(ctx, variants)
    pred = s.preds[0]
    cls = _label(pred) if ctx.task == "classification" else None
    sc = scores(ctx, s, cls)
    reasons = []
    for i, f in enumerate(names, start=1):
        if row.get(f) == ctx.reference.get(f) or math.isnan(sc[i]):
            continue
        effect = sc[0] - sc[i]
        if abs(effect) > 1e-9:
            reasons.append({"feature": f, "value": _clean(row.get(f)), "effect": effect})
    reasons.sort(key=lambda r: (-abs(r["effect"]), r["feature"]))
    out: dict[str, Any] = {
        "task": ctx.task,
        "prediction": pred,
        "probabilities": _probabilities(ctx, s, 0),
        "reasons": reasons[:N_REASONS],
        "reasons_truncated": len(ctx.features) > len(names),
    }
    return out


def class_for(ctx: Context, row: dict[str, Any], positive: str | None) -> str | None:
    """The class whose probability is drawn: the one asked for, else the predicted one."""
    if ctx.task != "classification":
        return None
    if positive is not None:
        if ctx.classes is None or positive not in ctx.classes:
            raise ApiError(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "whatif_bad_goal",
                f"{positive!r} is not a class of this model",
            )
        return positive
    return _label(score_rows(ctx, [row]).preds[0])


# ───────────────────────────────────────────────────────────── sensitivity


def _numeric_grid(prof: dict[str, Any], n: int) -> list[float]:
    lo, hi = prof["min"], prof["max"]
    if hi <= lo:
        return [lo]
    pts = [lo + (hi - lo) * i / (n - 1) for i in range(n)]
    if prof.get("integer"):
        pts = [float(round(p)) for p in pts]
    return sorted(set(pts))


def _feature_or_error(ctx: Context, feature: Any) -> dict[str, Any]:
    if not isinstance(feature, str) or feature not in ctx.profiles:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "whatif_unknown_feature",
            f"{str(feature)[:MAX_TEXT]!r} is not an input of this model",
            feature=str(feature)[:MAX_TEXT],
        )
    return ctx.profiles[feature]


def sensitivity(ctx: Context, row: dict[str, Any], feature: Any, positive: str | None) -> dict[str, Any]:
    """Prediction against one feature, every other value held at ``row`` (an ICE line)."""
    prof = _feature_or_error(ctx, feature)
    if prof["kind"] == "other":
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "whatif_feature_not_changeable",
            f"{feature} cannot be varied",
            feature=feature,
            reason="other",
        )
    cls = class_for(ctx, row, positive)
    if prof["kind"] == "number":
        xs: list[Any] = _numeric_grid(prof, SENSITIVITY_POINTS)
        cur = row.get(feature)
        if isinstance(cur, (int, float)) and not isinstance(cur, bool) and cur not in xs:
            xs = sorted([*xs, cur])
    else:
        xs = list(prof["choices"])
        cur = row.get(feature)
        if cur is not None and cur not in xs:
            xs.append(cur)
    variants = [{**row, feature: x} for x in xs]
    s = score_rows(ctx, variants)
    sc = scores(ctx, s, cls)
    points = [
        {"x": x, "score": None if math.isnan(v) else v, "prediction": s.preds[i]}
        for i, (x, v) in enumerate(zip(xs, sc, strict=True))
    ]
    return {
        "feature": feature,
        "kind": prof["kind"],
        "class": cls,
        "current": _clean(row.get(feature)),
        "points": points,
    }


# ───────────────────────────────────────────────────────────── the search


def parse_goal(ctx: Context, goal: Any) -> dict[str, Any]:
    bad = ApiError(
        status.HTTP_422_UNPROCESSABLE_CONTENT,
        "whatif_bad_goal",
        "the goal must name a class, or a comparison and a number",
    )
    if not isinstance(goal, dict):
        raise bad
    if ctx.task == "classification":
        cls = goal.get("class")
        if not isinstance(cls, str) or not ctx.classes or cls not in ctx.classes:
            raise bad
        return {"kind": "class", "class": cls}
    op = goal.get("op")
    value = goal.get("value")
    if op not in ("at_least", "at_most", "about") or isinstance(value, bool):
        raise bad
    try:
        value = float(value)
    except (TypeError, ValueError) as exc:
        raise bad from exc
    if not math.isfinite(value):
        raise bad
    tol = goal.get("tolerance")
    if tol is None:
        info = ctx.target_info
        spread = (info.get("p95", 0) - info.get("p05", 0)) if info else 0.0
        tol = 0.05 * spread if spread > 0 else 0.05 * abs(value)
    try:
        tol = abs(float(tol))
    except (TypeError, ValueError) as exc:
        raise bad from exc
    return {"kind": "value", "op": op, "value": value, "tolerance": tol}


def _meets(goal: dict[str, Any], pred: Any) -> bool:
    if goal["kind"] == "class":
        return _label(pred) == goal["class"]
    if pred is None:
        return False
    p = float(pred)
    if goal["op"] == "at_least":
        return p >= goal["value"]
    if goal["op"] == "at_most":
        return p <= goal["value"]
    return abs(p - goal["value"]) <= goal["tolerance"]


def _candidates(prof: dict[str, Any], current: Any, n: int) -> list[Any]:
    if prof["kind"] == "number":
        pts = set(_numeric_grid(prof, n))
        for k in ("p05", "p25", "typical", "p75", "p95"):
            v = prof[k]
            pts.add(float(round(v)) if prof.get("integer") else v)
        vals = sorted(pts)
        if isinstance(current, (int, float)):
            vals = [v for v in vals if v != float(current)]
        if prof.get("integer"):
            return [int(v) for v in vals]
        return vals
    return [c for c in prof["choices"] if c != current]


def _distance(prof: dict[str, Any], old: Any, new: Any) -> float:
    if prof["kind"] == "number":
        span = prof["max"] - prof["min"]
        if old is None or span <= 0:
            return 1.0
        return abs(float(new) - float(old)) / span
    return CHOICE_COST


def _cost(ctx: Context, row: dict[str, Any], values: dict[str, Any]) -> float:
    return sum(_distance(ctx.profiles[f], row.get(f), v) for f, v in values.items()) + FEATURE_COST * len(values)


def validate_features(ctx: Context, features: Any) -> list[str]:
    if (
        not isinstance(features, list)
        or not 1 <= len(features) <= MAX_CHANGE_FEATURES
        or len(set(map(str, features))) != len(features)
    ):
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "whatif_changes_features_count",
            "mark between 1 and 3 different features that may change",
            max=MAX_CHANGE_FEATURES,
        )
    out = []
    for f in features:
        prof = _feature_or_error(ctx, f)
        if not prof["changeable"]:
            raise ApiError(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "whatif_feature_not_changeable",
                f"{f} cannot be suggested as a change",
                feature=f,
                reason=prof.get("blocked") or "other",
            )
        out.append(f)
    return out


def _refine(
    ctx: Context,
    row: dict[str, Any],
    goal: dict[str, Any],
    values: dict[str, Any],
    deadline: float,
    budget: list[int],
) -> dict[str, Any]:
    """Move each changed number back toward its original while the goal still holds."""
    best = dict(values)
    for f in sorted(best):
        prof = ctx.profiles[f]
        old = row.get(f)
        if prof["kind"] != "number" or old is None:
            continue
        lo_v, hi_v = float(old), float(best[f])
        for _ in range(2):
            if time.monotonic() >= deadline or budget[0] < REFINE_POINTS:
                return best
            pts = [lo_v + (hi_v - lo_v) * i / REFINE_POINTS for i in range(1, REFINE_POINTS + 1)]
            if prof.get("integer"):
                pts = sorted({float(round(p)) for p in pts})
            variants = [{**row, **best, f: p} for p in pts]
            budget[0] -= len(variants)
            s = score_rows(ctx, variants)
            ok = [p for p, pred in zip(pts, s.preds, strict=True) if _meets(goal, pred)]
            if not ok:
                break
            nearest = min(ok, key=lambda p: abs(p - float(old)))
            idx = pts.index(nearest)
            hi_v = nearest
            lo_v = pts[idx - 1] if idx > 0 else float(old)
            best[f] = int(nearest) if prof.get("integer") else nearest
    return best


def _fmt(v: Any) -> str:
    if isinstance(v, bool):
        return "yes" if v else "no"
    if isinstance(v, int):
        return str(v)
    if isinstance(v, float):
        return str(int(v)) if v == int(v) and abs(v) < 1e15 else f"{v:.4g}"
    return "empty" if v is None else str(v)


def _join(parts: list[str], word: str) -> str:
    if len(parts) <= 1:
        return "".join(parts)
    return ", ".join(parts[:-1]) + f" {word} " + parts[-1]


def _outcome(ctx: Context, pred: Any, lang: str) -> str:
    if ctx.task == "classification":
        return f"The model then predicts {pred}." if lang == "en" else f"Entonces el modelo predice {pred}."
    v = _fmt(float(pred)) if pred is not None else "?"
    return f"The model then predicts about {v}." if lang == "en" else f"Entonces el modelo predice cerca de {v}."


def _texts(ctx: Context, changes: list[dict[str, Any]], pred: Any) -> dict[str, str]:
    en = [f"{c['feature']} from {_fmt(c['from'])} to {_fmt(c['to'])}" for c in changes]
    es = [f"{c['feature']} de {_fmt(c['from'])} a {_fmt(c['to'])}" for c in changes]
    return {
        "en": f"Change {_join(en, 'and')}. {_outcome(ctx, pred, 'en')}",
        "es": f"Cambia {_join(es, 'y')}. {_outcome(ctx, pred, 'es')}",
    }


def find_changes(
    ctx: Context,
    row: dict[str, Any],
    features: list[str],
    goal: dict[str, Any],
    *,
    max_seconds: float,
    max_evals: int,
) -> dict[str, Any]:
    """The smallest changes to ``features`` (1-3) that make the model meet ``goal``."""
    start = time.monotonic()
    deadline = start + max_seconds
    budget = [max_evals]
    base = score_rows(ctx, [row])
    current = base.preds[0]
    result: dict[str, Any] = {
        "goal": goal,
        "features": features,
        "current_prediction": current,
        "already": _meets(goal, current),
        "found": False,
        "truncated": False,
        "evaluated": 0,
        "suggestions": [],
    }
    if result["already"]:
        return result

    hits: list[tuple[float, tuple[str, ...], dict[str, Any]]] = []
    truncated = False
    evaluated = 0
    for size in range(1, len(features) + 1):
        for combo in itertools.combinations(sorted(features), size):
            grids = [_candidates(ctx.profiles[f], row.get(f), GRID[size]) for f in combo]
            if any(not g for g in grids):
                continue
            product = itertools.product(*grids)
            while True:
                chunk = list(itertools.islice(product, CHUNK))
                if not chunk:
                    break
                if time.monotonic() >= deadline or budget[0] < len(chunk):
                    truncated = True
                    break
                budget[0] -= len(chunk)
                evaluated += len(chunk)
                variants = [{**row, **dict(zip(combo, vals, strict=True))} for vals in chunk]
                s = score_rows(ctx, variants)
                for vals, pred in zip(chunk, s.preds, strict=True):
                    if _meets(goal, pred):
                        values = dict(zip(combo, vals, strict=True))
                        hits.append((_cost(ctx, row, values), combo, values))
            if truncated:
                break
        if truncated:
            break

    # Best raw hit per feature set, then refine the cheapest few.
    best: dict[tuple[str, ...], tuple[float, dict[str, Any]]] = {}
    for cost, combo, values in sorted(hits, key=lambda h: (h[0], h[1], [str(v) for v in h[2].values()])):
        best.setdefault(combo, (cost, values))
    ranked = sorted(best.items(), key=lambda kv: (kv[1][0], kv[0]))[:REFINE_TOP]
    final: list[tuple[float, tuple[str, ...], dict[str, Any], Any]] = []
    for combo, (_, values) in ranked:
        refined = _refine(ctx, row, goal, values, deadline, budget)
        check = score_rows(ctx, [{**row, **refined}]).preds[0]
        if not _meets(goal, check):
            refined = values
            check = score_rows(ctx, [{**row, **refined}]).preds[0]
        final.append((_cost(ctx, row, refined), combo, refined, check))
    final.sort(key=lambda t: (t[0], t[1]))
    for cost, combo, values, pred in final[:N_SUGGESTIONS]:
        changes = [
            {"feature": f, "from": _clean(row.get(f)), "to": _clean(values[f])} for f in combo
        ]
        result["suggestions"].append(
            {
                "changes": changes,
                "prediction": pred,
                "cost": round(cost, 6),
                "text": _texts(ctx, changes, pred),
            }
        )
    result.update(
        found=bool(result["suggestions"]),
        truncated=truncated or time.monotonic() > deadline,
        evaluated=evaluated,
        seconds=round(time.monotonic() - start, 3),
    )
    return result
