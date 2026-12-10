"""Judge two sets of metrics with a tolerance: the core of "Reproduce run"."""

from __future__ import annotations

import math
from typing import Any

#: A model's numbers are expected to match to this relative tolerance by default.
DEFAULT_RTOL = 1e-6
DEFAULT_ATOL = 1e-9


def _num(v: Any) -> float | None:
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    f = float(v)
    return None if math.isnan(f) else f


def within(a: float, b: float, rtol: float, atol: float) -> bool:
    """Same rule as :func:`math.isclose`: ``|a-b| <= max(rtol*max(|a|,|b|), atol)``."""
    if math.isinf(a) or math.isinf(b):
        return a == b
    return math.isclose(a, b, rel_tol=rtol, abs_tol=atol)


def compare_metrics(
    original: dict[str, Any] | None,
    repeated: dict[str, Any] | None,
    *,
    rtol: float = DEFAULT_RTOL,
    atol: float = DEFAULT_ATOL,
) -> dict[str, Any]:
    """Per-metric comparison of two metric dicts.

    Returns ``{"match": bool, "metrics": [...], "missing": [...], "extra": [...], "max_rel_diff"}``.
    Only numeric metrics are compared; a metric present on one side only is listed, and makes
    ``match`` false when it is missing from the repeat (the repeat lost something).
    """
    orig = original or {}
    rep = repeated or {}
    rows: list[dict[str, Any]] = []
    worst = 0.0
    for key in sorted(orig):
        a = _num(orig[key])
        if a is None:
            continue
        b = _num(rep.get(key))
        if b is None:
            continue
        diff = abs(a - b)
        denom = max(abs(a), abs(b))
        rel = diff / denom if denom else 0.0
        ok = within(a, b, rtol, atol)
        if not ok:
            worst = max(worst, rel)
        rows.append(
            {"metric": key, "original": a, "repeated": b, "abs_diff": diff, "rel_diff": rel, "ok": ok}
        )
    compared = {r["metric"] for r in rows}
    missing = sorted(k for k in orig if _num(orig[k]) is not None and k not in compared)
    extra = sorted(k for k in rep if _num(rep[k]) is not None and k not in orig)
    match = bool(rows) and all(r["ok"] for r in rows) and not missing
    return {
        "match": match,
        "metrics": rows,
        "missing": missing,
        "extra": extra,
        "max_rel_diff": worst,
    }


def trial_key(trial: dict[str, Any]) -> tuple[str, str, str]:
    """How two runs' trials are paired: model, kind and display name."""
    return (str(trial.get("model_id")), str(trial.get("kind")), str(trial.get("name") or ""))


def compare_trials(
    original: list[dict[str, Any]],
    repeated: list[dict[str, Any]],
    *,
    rtol: float = DEFAULT_RTOL,
    atol: float = DEFAULT_ATOL,
) -> dict[str, Any]:
    """Pair the trials of two runs and compare each pair's metrics.

    Each trial dict needs ``model_id``, ``kind``, ``name``, ``status``, ``metrics`` and
    optionally ``id`` and ``rank``. Unpaired trials are reported, never ignored.
    """
    by_key: dict[tuple[str, str, str], dict[str, Any]] = {}
    for t in repeated:
        by_key.setdefault(trial_key(t), t)
    pairs: list[dict[str, Any]] = []
    only_original: list[dict[str, Any]] = []
    used: set[tuple[str, str, str]] = set()
    for t in original:
        k = trial_key(t)
        other = by_key.get(k)
        if other is None:
            only_original.append({"model_id": t.get("model_id"), "kind": t.get("kind"), "name": t.get("name")})
            continue
        used.add(k)
        if other.get("status") != "succeeded" or t.get("status") != "succeeded":
            pairs.append(
                {
                    "model_id": t.get("model_id"),
                    "kind": t.get("kind"),
                    "name": t.get("name"),
                    "original_trial_id": t.get("id"),
                    "repeated_trial_id": other.get("id"),
                    "match": False,
                    "reason": "trial_not_succeeded",
                    "original_status": t.get("status"),
                    "repeated_status": other.get("status"),
                    "metrics": [],
                }
            )
            continue
        cmp = compare_metrics(t.get("metrics"), other.get("metrics"), rtol=rtol, atol=atol)
        pairs.append(
            {
                "model_id": t.get("model_id"),
                "kind": t.get("kind"),
                "name": t.get("name"),
                "original_trial_id": t.get("id"),
                "repeated_trial_id": other.get("id"),
                "original_rank": t.get("rank"),
                "repeated_rank": other.get("rank"),
                **cmp,
            }
        )
    only_repeated = [
        {"model_id": t.get("model_id"), "kind": t.get("kind"), "name": t.get("name")}
        for k, t in by_key.items()
        if k not in used
    ]
    n_match = sum(1 for p in pairs if p["match"])
    ranks_same = all(
        p.get("original_rank") == p.get("repeated_rank") for p in pairs if "original_rank" in p
    )
    overall = bool(pairs) and n_match == len(pairs) and not only_original and not only_repeated
    return {
        "match": overall,
        "trials_compared": len(pairs),
        "trials_matching": n_match,
        "ranking_same": ranks_same,
        "pairs": pairs,
        "only_in_original": only_original,
        "only_in_repeat": only_repeated,
    }


def diff_environments(a: list[str] | None, b: list[str] | None) -> dict[str, Any]:
    """Packages that differ between two freezes: added, removed, changed."""

    def parse(lines: list[str] | None) -> dict[str, str]:
        out: dict[str, str] = {}
        for line in lines or []:
            name, _, ver = line.partition("==")
            out[name.lower().replace("_", "-")] = ver
        return out

    pa, pb = parse(a), parse(b)
    changed = [
        {"package": k, "original": pa[k], "repeated": pb[k]} for k in sorted(pa) if k in pb and pa[k] != pb[k]
    ]
    return {
        "same": pa == pb,
        "removed": sorted(k for k in pa if k not in pb),
        "added": sorted(k for k in pb if k not in pa),
        "changed": changed,
    }
