"""Compact reference profiles and the distances between a profile and new values.

A profile keeps only bucket edges and shares (never the raw rows), so a deployment's
baseline is a few kilobytes of JSON. PSI follows the same rules as the input-drift monitor
(:mod:`pycaret_server.drift_monitor`): quantile buckets for numbers, frequency buckets for
categories and low-cardinality numbers with levels under 5% pooled into "other" and additive
smoothing. Jensen-Shannon distance (base 2, in [0, 1]) is reported next to PSI because it is
bounded and symmetric.
"""

from __future__ import annotations

import math
from collections import Counter
from typing import Any

PSI_BINS = 10
MIN_LEVEL_SHARE = 0.05
LEVEL_SMOOTHING = 0.5
MAX_LEVELS = 200
RANGE_TOLERANCE = 0.05
OTHER = "(other)"


def is_missing(v: Any) -> bool:
    return v is None or (isinstance(v, float) and math.isnan(v))


def as_number(v: Any) -> float | None:
    """``v`` as a finite float, else ``None`` (booleans are not numbers here)."""
    if isinstance(v, bool) or v is None:
        return None
    if isinstance(v, (int, float)):
        f = float(v)
        return f if math.isfinite(f) else None
    if isinstance(v, str):
        try:
            f = float(v.strip())
        except ValueError:
            return None
        return f if math.isfinite(f) else None
    return None


def looks_numeric(values: list[Any]) -> bool:
    present = [v for v in values if not is_missing(v)]
    if not present:
        return False
    n = sum(1 for v in present if isinstance(v, (int, float)) and not isinstance(v, bool))
    return n / len(present) >= 0.8


def _quantile(sorted_values: list[float], q: float) -> float:
    idx = max(0, min(len(sorted_values) - 1, int(q * (len(sorted_values) - 1))))
    return sorted_values[idx]


def bucket_index(v: float, edges: list[float]) -> int:
    """Index of the bucket of ``v`` (``v <= edges[i + 1]``; outside values go to the end buckets)."""
    for i in range(len(edges) - 1):
        if v <= edges[i + 1]:
            return i
    return len(edges) - 2


def _shares(counts: list[float]) -> list[float]:
    total = sum(counts) or 1.0
    return [c / total for c in counts]


def numeric_profile(values: list[Any]) -> dict[str, Any]:
    """Quantile buckets, range and missing rate of a numeric column."""
    n = len(values)
    nums = [x for x in (as_number(v) for v in values) if x is not None]
    missing = sum(1 for v in values if is_missing(v))
    out: dict[str, Any] = {
        "kind": "number",
        "n": n,
        "missing_rate": round(missing / n, 6) if n else 0.0,
    }
    if not nums:
        out.update(edges=[], shares=[], min=None, max=None, mean=None)
        return out
    s = sorted(nums)
    distinct = sorted(set(s))
    out.update(min=s[0], max=s[-1], mean=sum(s) / len(s))
    if len(distinct) <= PSI_BINS:
        cnt = Counter(_level(x) for x in s)
        out["levels"] = {k: c / len(s) for k, c in cnt.items()}
        out["edges"], out["shares"] = [], []
        return out
    edges = sorted({_quantile(s, i / PSI_BINS) for i in range(PSI_BINS + 1)})
    if len(edges) < 2:
        out.update(edges=[], shares=[])
        return out
    counts = [0.0] * (len(edges) - 1)
    for x in s:
        counts[bucket_index(x, edges)] += 1
    out["edges"] = edges
    out["shares"] = _shares(counts)
    return out


def _level(v: Any) -> str:
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v)


def choice_profile(values: list[Any]) -> dict[str, Any]:
    """Level shares (top ``MAX_LEVELS``) and missing rate of a categorical column."""
    n = len(values)
    present = [_level(v) for v in values if not is_missing(v)]
    cnt = Counter(present)
    total = len(present) or 1
    ranked = sorted(cnt.items(), key=lambda kv: (-kv[1], kv[0]))
    return {
        "kind": "choice",
        "n": n,
        "missing_rate": round((n - len(present)) / n, 6) if n else 0.0,
        "levels": {k: c / total for k, c in ranked[:MAX_LEVELS]},
        "n_levels": len(cnt),
        "complete": len(cnt) <= MAX_LEVELS,
    }


def column_profile(values: list[Any]) -> dict[str, Any]:
    return numeric_profile(values) if looks_numeric(values) else choice_profile(values)


def _freq_psi(ref_levels: dict[str, float], values: list[str]) -> tuple[float | None, float | None]:
    """(PSI, JS distance) over level frequencies with pooling of rare reference levels."""
    keep = [
        k
        for k, s in sorted(ref_levels.items(), key=lambda kv: (-kv[1], kv[0]))[:PSI_BINS]
        if s >= MIN_LEVEL_SHARE
    ]
    if not keep or not values:
        return None, None
    keep_set = set(keep)
    buckets = [*keep, OTHER]
    ref = [ref_levels.get(k, 0.0) for k in keep]
    ref.append(max(0.0, 1.0 - sum(ref)))
    cur_cnt = Counter(v if v in keep_set else OTHER for v in values)
    cur = [float(cur_cnt.get(b, 0)) for b in buckets]
    return _psi_from(ref, cur, len(values)), js_distance(ref, _shares(cur))


def _psi_from(ref_shares: list[float], cur_counts: list[float], n_cur: int) -> float:
    """PSI of current counts against reference shares, smoothed like the drift monitor."""
    k = len(ref_shares)
    # Reference shares are turned back into pseudo-counts at the current sample size so both
    # sides get the same additive smoothing.
    ref_counts = [s * max(n_cur, 1) for s in ref_shares]
    rt = sum(ref_counts) + LEVEL_SMOOTHING * k
    ct = sum(cur_counts) + LEVEL_SMOOTHING * k
    psi = 0.0
    for r, c in zip(ref_counts, cur_counts, strict=True):
        rp = (r + LEVEL_SMOOTHING) / rt
        cp = (c + LEVEL_SMOOTHING) / ct
        psi += (cp - rp) * math.log(cp / rp)
    return abs(psi)


def js_distance(p: list[float], q: list[float]) -> float:
    """Jensen-Shannon distance (sqrt of the divergence, base 2) between two share vectors."""
    ps, qs = sum(p) or 1.0, sum(q) or 1.0
    p = [x / ps for x in p]
    q = [x / qs for x in q]
    m = [(a + b) / 2 for a, b in zip(p, q, strict=True)]

    def kl(a: list[float], b: list[float]) -> float:
        return sum(x * math.log2(x / y) for x, y in zip(a, b, strict=True) if x > 0 and y > 0)

    return math.sqrt(max(0.0, (kl(p, m) + kl(q, m)) / 2))


def drift(profile: dict[str, Any], values: list[Any]) -> tuple[float | None, float | None]:
    """(PSI, JS distance) of ``values`` against ``profile``; ``(None, None)`` when not measurable."""
    present = [v for v in values if not is_missing(v)]
    if not present:
        return None, None
    if profile.get("kind") == "number":
        if profile.get("levels"):
            return _freq_psi(
                profile["levels"],
                [_level(x) for x in (as_number(v) for v in present) if x is not None],
            )
        edges = profile.get("edges") or []
        if len(edges) < 2:
            return None, None
        nums = [x for x in (as_number(v) for v in present) if x is not None]
        if not nums:
            return None, None
        counts = [0.0] * (len(edges) - 1)
        for x in nums:
            counts[bucket_index(x, edges)] += 1
        ref = list(profile.get("shares") or [])
        return _psi_from(ref, counts, len(nums)), js_distance(ref, _shares(counts))
    return _freq_psi(profile.get("levels") or {}, [_level(v) for v in present])


def quality(profile: dict[str, Any], values: list[Any], present_rows: int) -> dict[str, Any]:
    """Missing / out-of-range / new-category / type-violation rates of ``values`` for one column.

    ``present_rows`` = rows that had the column at all (absent columns are schema violations,
    counted by the caller).
    """
    n = len(values)
    out: dict[str, Any] = {"n": n}
    if n == 0:
        return out
    missing = sum(1 for v in values if is_missing(v))
    out["missing_rate"] = round(missing / n, 6)
    out["missing_increase"] = round(
        max(0.0, missing / n - float(profile.get("missing_rate") or 0.0)), 6
    )
    present = [v for v in values if not is_missing(v)]
    if profile.get("kind") == "number":
        nums = [as_number(v) for v in present]
        bad_type = sum(1 for x in nums if x is None)
        out["type_violation_rate"] = round(bad_type / n, 6)
        lo, hi = profile.get("min"), profile.get("max")
        if lo is not None and hi is not None:
            pad = RANGE_TOLERANCE * (hi - lo) if hi > lo else RANGE_TOLERANCE * max(abs(hi), 1.0)
            oor = sum(1 for x in nums if x is not None and (x < lo - pad or x > hi + pad))
            out["out_of_range_rate"] = round(oor / n, 6)
    else:
        if profile.get("complete"):
            known = set(profile.get("levels") or {})
            new = [_level(v) for v in present if _level(v) not in known]
            out["new_category_rate"] = round(len(new) / n, 6)
            if new:
                out["new_levels"] = [k for k, _ in Counter(new).most_common(5)]
    return out


def ndcg(reference: dict[str, float], current: dict[str, float]) -> float | None:
    """NDCG of the current attribution ranking, gains = reference importance (1 = same order)."""
    feats = [f for f in reference if f in current]
    if len(feats) < 2:
        return None
    ideal = sorted((reference[f] for f in feats), reverse=True)
    order = sorted(feats, key=lambda f: (-current[f], f))

    def dcg(gains: list[float]) -> float:
        return sum(g / math.log2(i + 2) for i, g in enumerate(gains))

    best = dcg(ideal)
    if best <= 0:
        return None
    return dcg([reference[f] for f in order]) / best
