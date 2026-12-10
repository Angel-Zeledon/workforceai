"""Samples of a partitioned dataset, drawn part by part.

Strategies (all seeded, so the same request gives the same rows):

``random``
    Each row kept with probability ``rows / total`` (+5 % so the target is
    reached), then trimmed to exactly ``rows``.
``stratified``
    Exact class counts first (one pass), then a quota per class: proportional,
    raised to ``scale_stratified_min_per_class`` (or all of a small class), and
    the large classes trimmed so the total stays ``rows``. Every class survives.
``time_recent``
    The ``rows`` most recent rows by ``time_column``, in time order (a running
    top-N, so memory stays at ``rows``). For forecasting and drift-prone data.
``time_ordered``
    A random sample returned in time order (no future rows shuffled before past).

``auto`` picks stratified for classification, time_recent for time series,
time_ordered when a date column is given, else random.
"""

from __future__ import annotations

from typing import Any

import numpy as np

from pycaret_server.scale.errors import ScaleError
from pycaret_server.scale.store import PartitionedDataset, iter_frames

STRATEGIES = ("auto", "random", "stratified", "time_recent", "time_ordered")
_OVERSAMPLE = 1.05


def _settings() -> Any:
    from pycaret_server.config import get_settings

    return get_settings()


def choose_strategy(task: str | None, target: str | None, time_column: str | None) -> str:
    if task == "time_series":
        return "time_recent"
    if task == "classification" and target:
        return "stratified"
    if time_column:
        return "time_ordered"
    return "random"


def _check_column(ds: PartitionedDataset, column: str | None, what: str) -> None:
    if column and column not in ds.column_names:
        raise ScaleError(
            "scale_column_not_found",
            f"The column {column!r} ({what}) is not in this dataset.",
            column=column,
            what=what,
        )


def quotas(counts: dict[Any, int], rows: int, min_per_class: int) -> dict[Any, int]:
    """Rows to keep per class: proportional, a floor per class, total ``rows``."""
    total = sum(counts.values())
    if total <= rows:
        return dict(counts)
    q = {k: min(n, max(min_per_class, int(round(rows * n / total)))) for k, n in counts.items()}
    over = sum(q.values()) - rows
    if over > 0:
        # Take the surplus from the classes above their floor, largest first.
        for k in sorted(q, key=lambda c: -q[c]):
            if over <= 0:
                break
            spare = q[k] - min(counts[k], min_per_class)
            cut = min(spare, over)
            q[k] -= cut
            over -= cut
    elif over < 0:
        for k in sorted(q, key=lambda c: -counts[c]):
            if over >= 0:
                break
            room = counts[k] - q[k]
            add = min(room, -over)
            q[k] += add
            over += add
    return q


def plan(
    ds: PartitionedDataset,
    *,
    rows: int,
    strategy: str = "auto",
    task: str | None = None,
    target: str | None = None,
    time_column: str | None = None,
    seed: int = 0,
) -> dict[str, Any]:
    """What :func:`draw` would do: strategy, sizes and the class distribution before / after."""
    from pycaret_server.scale.profile import class_counts

    if strategy not in STRATEGIES:
        raise ScaleError(
            "scale_sample_strategy_unknown",
            f"Unknown sampling strategy {strategy!r}.",
            strategy=str(strategy)[:40],
        )
    rows = int(rows)
    cap = int(_settings().scale_automl_sample_max_rows)
    if rows < 1 or rows > cap:
        raise ScaleError(
            "scale_sample_rows_out_of_range",
            f"The sample size must be between 1 and {cap:,} rows.",
            max_rows=cap,
        )
    _check_column(ds, target, "target")
    _check_column(ds, time_column, "date")
    chosen = choose_strategy(task, target, time_column) if strategy == "auto" else strategy
    if chosen == "stratified" and not target:
        raise ScaleError(
            "scale_sample_needs_target",
            "A stratified sample needs the target column.",
        )
    if chosen in ("time_recent", "time_ordered") and not time_column:
        raise ScaleError(
            "scale_sample_needs_time_column",
            "A time-aware sample needs the date column.",
        )
    total = ds.rows
    out: dict[str, Any] = {
        "strategy": chosen if total > rows else "all",
        "requested_strategy": strategy,
        "total_rows": total,
        "sample_rows": min(rows, total),
        "fraction": round(min(1.0, rows / total), 6) if total else 1.0,
        "target": target,
        "time_column": time_column,
        "seed": int(seed),
    }
    if target and (chosen == "stratified" or task == "classification"):
        counts = class_counts(ds, target)
        q = (
            quotas(counts, rows, int(_settings().scale_stratified_min_per_class))
            if chosen == "stratified"
            else {k: int(round(n * min(1.0, rows / total))) for k, n in counts.items()}
        )
        out["classes"] = [
            {
                "value": None if k is None else (k if isinstance(k, (int, float, bool)) else str(k)),
                "rows": int(counts[k]),
                "pct": round(100.0 * counts[k] / total, 3) if total else 0.0,
                "sample_rows": int(q.get(k, 0)),
                "sample_pct": round(100.0 * q.get(k, 0) / max(1, sum(q.values())), 3),
            }
            for k in sorted(counts, key=lambda c: -counts[c])[:50]
        ]
        out["_quotas"] = q
    return out


def draw(ds: PartitionedDataset, p: dict[str, Any]) -> Any:
    """The sample described by plan ``p`` as one pandas frame (at most ``sample_rows`` rows)."""
    import pandas as pd

    from pycaret_server.scale import memory

    rows = int(p["sample_rows"])
    memory.admit(rows, ds.row_bytes or 64.0, what="the sample")
    strategy = p["strategy"]
    seed = int(p.get("seed") or 0)
    if strategy == "all":
        frames = list(iter_frames(ds))
        return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()
    if strategy == "time_recent":
        return _recent(ds, rows, str(p["time_column"]))
    total = max(1, ds.rows)
    target = p.get("target")
    q = p.get("_quotas") if strategy == "stratified" else None
    probs: dict[Any, float] | None = None
    if q is not None:
        from pycaret_server.scale.profile import class_counts

        counts = class_counts(ds, str(target))
        probs = {k: min(1.0, _OVERSAMPLE * q.get(k, 0) / n) for k, n in counts.items() if n}
    keep: list[Any] = []
    base_p = min(1.0, _OVERSAMPLE * rows / total)
    for i, frame in enumerate(iter_frames(ds)):
        rng = np.random.default_rng([seed, i])
        u = rng.random(len(frame))
        if probs is not None:
            col = frame[str(target)]
            pv = col.map(lambda v: probs.get(None if v != v else v, 0.0)).to_numpy(dtype="float64")
            mask = u < pv
        else:
            mask = u < base_p
        if mask.any():
            keep.append(frame[mask])
    sample = pd.concat(keep, ignore_index=True) if keep else pd.DataFrame(columns=ds.column_names)
    rng = np.random.default_rng([seed, 1_000_003])
    if q is not None:
        parts = []
        col = sample[str(target)]
        for k, want in q.items():
            idx = np.flatnonzero(col.isna().to_numpy() if k is None else (col == k).to_numpy())
            if len(idx) > want:
                idx = np.sort(rng.choice(idx, size=want, replace=False))
            parts.append(idx)
        chosen = np.sort(np.concatenate(parts)) if parts else np.empty(0, dtype=int)
        sample = sample.iloc[chosen].reset_index(drop=True)
    elif len(sample) > rows:
        idx = np.sort(rng.choice(len(sample), size=rows, replace=False))
        sample = sample.iloc[idx].reset_index(drop=True)
    if strategy == "time_ordered":
        key = _time_key(sample[str(p["time_column"])])
        sample = sample.assign(_pc_t=key).sort_values("_pc_t", kind="stable")
        sample = sample.drop(columns="_pc_t").reset_index(drop=True)
    return sample


def _time_key(s: Any) -> Any:
    import pandas as pd

    if pd.api.types.is_datetime64_any_dtype(s) or pd.api.types.is_numeric_dtype(s):
        return s
    return pd.to_datetime(s, errors="coerce", utc=True)


def _recent(ds: PartitionedDataset, rows: int, time_column: str) -> Any:
    """Running top-``rows`` by time; memory stays at ``rows`` plus one part."""
    import pandas as pd

    best: Any = None
    for frame in iter_frames(ds):
        frame = frame.assign(_pc_t=_time_key(frame[time_column]))
        frame = frame[frame["_pc_t"].notna()]
        merged = frame if best is None else pd.concat([best, frame], ignore_index=True)
        best = merged.nlargest(rows, "_pc_t", keep="last") if len(merged) > rows else merged
    if best is None:
        return pd.DataFrame(columns=ds.column_names)
    best = best.sort_values("_pc_t", kind="stable").drop(columns="_pc_t")
    return best.reset_index(drop=True)


def public_plan(p: dict[str, Any]) -> dict[str, Any]:
    """The plan without its private keys (for the API and the run snapshot)."""
    return {k: v for k, v in p.items() if not k.startswith("_")}
