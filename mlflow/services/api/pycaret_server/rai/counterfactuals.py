"""Counterfactual examples: the nearest feasible changes to a row that give a wanted outcome.

Feasible means: immutable inputs keep their value (protected attributes and identifiers are
always immutable), every changed value stays inside the user's range (``{min, max}`` for
numbers, ``{choices}`` for categories) and inside what the model saw in training, and at most
``max_changes`` inputs change.

Search (deterministic, bounded by rows scored and time):

1. *Neighbours already there.* Holdout rows the model already puts in the goal, nearest first
   (range-normalised distance on the changeable inputs). Each donates its changeable values to
   the row (immutable inputs untouched, out-of-range values skipped).
2. *Sparsify.* Changes are reverted one at a time (smallest first) while the goal still holds,
   then each changed number is moved back toward the original by bisection.
3. *One-input grid.* The what-if grid over each changeable input on its own.

Candidates are ranked by cost = normalised distance + 0.1 per changed input; the answer favours
different sets of changed inputs (diversity) before repeating one.
"""

from __future__ import annotations

import math
import time
from typing import Any

from pycaret_server.whatif import engine as wi
from pycaret_server.xai.shapley import ExplainError

MAX_CHANGES = 5
MAX_COUNT = 5
NEIGHBOURS = 40
BISECT_STEPS = 6
FEATURE_COST = 0.1
CHOICE_COST = 0.5


def parse_constraints(
    md: Any, immutable: Any, ranges: Any
) -> tuple[set[str], dict[str, dict[str, Any]], list[str]]:
    """``(immutable, ranges, changeable)``: user constraints merged with the always-immutable inputs."""
    ctx = md.ctx
    imm: set[str] = set()
    if immutable is not None:
        if not isinstance(immutable, list) or len(immutable) > len(ctx.features) + 5:
            raise ExplainError("cf_bad_constraints", "immutable must be a list of input names")
        for f in immutable:
            if f not in ctx.profiles:
                raise ExplainError(
                    "explain_unknown_feature",
                    f"{str(f)[:200]!r} is not an input of this model",
                    feature=str(f)[:200],
                )
            imm.add(f)
    rng: dict[str, dict[str, Any]] = {}
    if ranges is not None:
        if not isinstance(ranges, dict):
            raise ExplainError("cf_bad_constraints", "ranges must be an object of input -> range")
        for f, r in ranges.items():
            prof = ctx.profiles.get(f)
            if prof is None:
                raise ExplainError(
                    "explain_unknown_feature",
                    f"{str(f)[:200]!r} is not an input of this model",
                    feature=str(f)[:200],
                )
            if not isinstance(r, dict):
                raise ExplainError("cf_bad_range", f"the range of {f} is not valid", feature=f)
            if prof["kind"] == "number":
                lo, hi = r.get("min"), r.get("max")
                try:
                    lo = None if lo is None else float(lo)
                    hi = None if hi is None else float(hi)
                except (TypeError, ValueError) as exc:
                    raise ExplainError(
                        "cf_bad_range", f"the range of {f} is not valid", feature=f
                    ) from exc
                if (lo is not None and not math.isfinite(lo)) or (
                    hi is not None and not math.isfinite(hi)
                ):
                    raise ExplainError("cf_bad_range", f"the range of {f} is not valid", feature=f)
                if lo is not None and hi is not None and lo > hi:
                    raise ExplainError("cf_bad_range", f"the range of {f} is not valid", feature=f)
                rng[f] = {"min": lo, "max": hi}
            else:
                choices = r.get("choices")
                if not isinstance(choices, list) or not choices:
                    raise ExplainError("cf_bad_range", f"the range of {f} is not valid", feature=f)
                rng[f] = {"choices": [str(c) for c in choices]}
    changeable = [
        f
        for f in ctx.features
        if f not in imm and ctx.profiles[f].get("changeable") and ctx.profiles[f]["kind"] != "other"
    ]
    return imm, rng, changeable


def _allowed(md: Any, rng: dict[str, dict[str, Any]], f: str, v: Any) -> bool:
    prof = md.ctx.profiles[f]
    if v is None:
        return False
    if prof["kind"] == "number":
        try:
            x = float(v)
        except (TypeError, ValueError):
            return False
        if not math.isfinite(x):
            return False
        r = rng.get(f, {})
        lo = r.get("min") if r.get("min") is not None else prof["min"]
        hi = r.get("max") if r.get("max") is not None else prof["max"]
        return lo - 1e-9 <= x <= hi + 1e-9
    choices = rng.get(f, {}).get("choices")
    if choices is not None:
        return str(v) in choices
    return prof.get("more") or str(v) in [str(c) for c in prof.get("choices") or []]


def _dist(md: Any, f: str, old: Any, new: Any) -> float:
    prof = md.ctx.profiles[f]
    if prof["kind"] == "number":
        span = prof["max"] - prof["min"]
        if old is None or span <= 0:
            return 1.0
        try:
            return abs(float(new) - float(old)) / span
        except (TypeError, ValueError):
            return 1.0
    return CHOICE_COST


def _same(a: Any, b: Any) -> bool:
    if isinstance(a, (int, float)) and isinstance(b, (int, float)) and not isinstance(a, bool):
        return math.isclose(float(a), float(b), rel_tol=1e-9, abs_tol=1e-12)
    return str(a) == str(b)


def _cost(md: Any, row: dict[str, Any], changes: dict[str, Any]) -> float:
    return sum(_dist(md, f, row.get(f), v) for f, v in changes.items()) + FEATURE_COST * len(
        changes
    )


def search(
    md: Any,
    row: dict[str, Any],
    goal: dict[str, Any],
    *,
    immutable: Any = None,
    ranges: Any = None,
    max_changes: int = 3,
    count: int = 3,
    max_seconds: float = 6.0,
    max_evals: int = 20_000,
) -> dict[str, Any]:
    """Up to ``count`` diverse counterfactuals for ``row`` (see the module docstring)."""
    ctx = md.ctx
    max_changes = max(1, min(MAX_CHANGES, int(max_changes)))
    count = max(1, min(MAX_COUNT, int(count)))
    imm, rng, changeable = parse_constraints(md, immutable, ranges)
    deadline = time.monotonic() + max_seconds
    budget = [max_evals]
    evaluated = [0]
    truncated = [False]

    def score(rows: list[dict[str, Any]]) -> list[Any]:
        if not rows:
            return []
        if time.monotonic() >= deadline or budget[0] < len(rows):
            truncated[0] = True
            return [None] * len(rows)
        budget[0] -= len(rows)
        evaluated[0] += len(rows)
        return wi.score_rows(ctx, rows).preds

    current = score([row])[0]
    result: dict[str, Any] = {
        "goal": goal,
        "current_prediction": current,
        "already": wi._meets(goal, current),  # noqa: SLF001
        "found": False,
        "immutable": sorted(set(ctx.features) - set(changeable)),
        "changeable": changeable,
        "counterfactuals": [],
    }
    if result["already"] or not changeable:
        result.update(evaluated=evaluated[0], truncated=False)
        return result

    candidates: list[dict[str, Any]] = []

    def sparsify(changes: dict[str, Any]) -> dict[str, Any]:
        changes = dict(changes)
        for f in sorted(changes, key=lambda k: (_dist(md, k, row.get(k), changes[k]), k)):
            if len(changes) <= 1:
                break
            trial = {k: v for k, v in changes.items() if k != f}
            pred = score([{**row, **trial}])[0]
            if pred is not None and wi._meets(goal, pred):  # noqa: SLF001
                changes = trial
        for f in sorted(changes):
            prof = ctx.profiles[f]
            old = row.get(f)
            if (
                prof["kind"] != "number"
                or not isinstance(old, (int, float))
                or isinstance(old, bool)
            ):
                continue
            good, bad = float(changes[f]), float(old)
            for _ in range(BISECT_STEPS):
                mid = (good + bad) / 2
                if prof.get("integer"):
                    mid = float(round(mid))
                if _same(mid, good) or _same(mid, bad):
                    break
                pred = score([{**row, **changes, f: int(mid) if prof.get("integer") else mid}])[0]
                if pred is not None and wi._meets(goal, pred):  # noqa: SLF001
                    good = mid
                else:
                    bad = mid
            changes[f] = int(good) if prof.get("integer") else good
        return changes

    # 1. Neighbours the model already puts in the goal.
    vals = md.values()
    labels = score([dict(zip(md.features, r, strict=True)) for r in vals[: min(len(vals), 2000)]])
    donors = [i for i, p in enumerate(labels) if p is not None and wi._meets(goal, p)]  # noqa: SLF001

    def donor_dist(i: int) -> float:
        r = dict(zip(md.features, vals[i], strict=True))
        return sum(
            0.0 if _same(r[f], row.get(f)) else _dist(md, f, row.get(f), r[f]) for f in changeable
        )

    donors.sort(key=lambda i: (donor_dist(i), i))
    for i in donors[:NEIGHBOURS]:
        if truncated[0]:
            break
        donor = dict(zip(md.features, vals[i], strict=True))
        changes = {
            f: wi._clean(donor[f])  # noqa: SLF001
            for f in changeable
            if not _same(donor[f], row.get(f)) and _allowed(md, rng, f, donor[f])
        }
        if not changes:
            continue
        pred = score([{**row, **changes}])[0]
        if pred is None or not wi._meets(goal, pred):  # noqa: SLF001
            continue
        changes = sparsify(changes)
        if len(changes) <= max_changes:
            candidates.append(changes)

    # 3. One input at a time over the what-if grid.
    for f in changeable:
        if truncated[0]:
            break
        prof = ctx.profiles[f]
        grid = [v for v in wi._candidates(prof, row.get(f), wi.GRID[1]) if _allowed(md, rng, f, v)]  # noqa: SLF001
        preds = score([{**row, f: v} for v in grid])
        hits = [v for v, p in zip(grid, preds, strict=True) if p is not None and wi._meets(goal, p)]  # noqa: SLF001
        if hits:
            best = min(hits, key=lambda v: (_dist(md, f, row.get(f), v), str(v)))
            candidates.append(sparsify({f: best}))

    # Rank, deduplicate, prefer diverse sets of changed inputs.
    seen: set[tuple] = set()
    ranked = []
    for ch in sorted(candidates, key=lambda c: (_cost(md, row, c), sorted(c))):
        key = tuple(sorted((k, str(v)) for k, v in ch.items()))
        if key in seen:
            continue
        seen.add(key)
        ranked.append(ch)
    chosen: list[dict[str, Any]] = []
    used_sets: set[frozenset] = set()
    for ch in ranked:
        if frozenset(ch) not in used_sets:
            chosen.append(ch)
            used_sets.add(frozenset(ch))
        if len(chosen) >= count:
            break
    for ch in ranked:
        if len(chosen) >= count:
            break
        if ch not in chosen:
            chosen.append(ch)
    finals = score([{**row, **ch} for ch in chosen])
    for ch, pred in zip(chosen, finals, strict=True):
        if pred is None or not wi._meets(goal, pred):  # noqa: SLF001
            continue
        changes = [
            {"feature": f, "from": wi._clean(row.get(f)), "to": wi._clean(v)}
            for f, v in sorted(ch.items())
        ]  # noqa: SLF001
        result["counterfactuals"].append(
            {
                "changes": changes,
                "n_changes": len(changes),
                "prediction": pred,
                "cost": round(_cost(md, row, ch), 6),
                "text": wi._texts(ctx, changes, pred),  # noqa: SLF001
            }
        )
    result.update(
        found=bool(result["counterfactuals"]),
        evaluated=evaluated[0],
        truncated=bool(truncated[0]),
    )
    return result
