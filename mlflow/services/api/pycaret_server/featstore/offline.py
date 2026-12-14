"""Point-in-time correct joins: training tables without future values (no leakage).

For every label row ``(keys, t)`` and every feature view, the value taken is the
newest feature row with the same keys whose event time is **at or before** ``t``
and, when the view has a lookback (TTL), not older than ``t - ttl``. A feature
row stamped after the label time is never used. Views without a timestamp
column are static tables: a plain left join on the keys (the last row of a key
wins). A label table without a time column is joined "as of now".
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from pycaret_server.featstore.definition import key_part, to_utc_times


@dataclass
class ViewInput:
    """One feature view's share of a join."""

    view_id: str
    name: str
    entity_keys: list[str]
    timestamp_column: str | None
    ttl_seconds: int | None
    frame: Any  # pandas DataFrame of the source
    features: list[str]


@dataclass
class JoinResult:
    frame: Any
    matched: dict[str, int] = field(default_factory=dict)
    renamed: dict[str, dict[str, str]] = field(default_factory=dict)
    rows_without_time: int = 0
    rows_without_key: int = 0
    #: ``local`` (joined here) or ``warehouse`` (joined in the database).
    engine: str = "local"


def _key_columns(frame: Any, columns: list[str]) -> Any:
    import pandas as pd

    return pd.DataFrame(
        {f"__k{i}": frame[c].map(key_part).astype(object) for i, c in enumerate(columns)},
        index=frame.index,
    )


def output_names(label_columns: list[str], views: list[ViewInput]) -> dict[str, dict[str, str]]:
    """``{view_id: {feature: output column}}``; clashes become ``<view>__<feature>``."""
    taken = set(label_columns)
    counts: dict[str, int] = {}
    for v in views:
        for f in v.features:
            counts[f] = counts.get(f, 0) + 1
    out: dict[str, dict[str, str]] = {}
    for v in views:
        names: dict[str, str] = {}
        for f in v.features:
            col = f if (f not in taken and counts[f] == 1) else f"{v.name}__{f}"
            n = 2
            base = col
            while col in taken:
                col = f"{base}_{n}"
                n += 1
            taken.add(col)
            names[f] = col
        out[v.view_id] = names
    return out


def point_in_time_join(
    labels: Any,
    *,
    key_map: dict[str, str],
    label_time_column: str | None,
    views: list[ViewInput],
    now: datetime | None = None,
) -> JoinResult:
    """``labels`` with every view's features added, as of each row's time."""
    import pandas as pd

    out = labels.reset_index(drop=True).copy()
    row_ids = pd.RangeIndex(len(out))
    if label_time_column:
        label_t = to_utc_times(out[label_time_column])
    else:
        label_t = pd.Series(
            pd.Timestamp(now or datetime.now(UTC)), index=row_ids
        ).astype("datetime64[ns, UTC]")
    names = output_names([str(c) for c in out.columns], views)
    result = JoinResult(frame=out, renamed={})
    result.rows_without_time = int(label_t.isna().sum())
    no_key_rows: set[int] = set()

    for v in views:
        label_cols = [key_map.get(k, k) for k in v.entity_keys]
        left = _key_columns(out, label_cols)
        key_cols = list(left.columns)
        left["__row"] = row_ids
        has_key = left[key_cols].notna().all(axis=1)
        no_key_rows.update(int(i) for i in left.index[~has_key])

        src = v.frame.reset_index(drop=True)
        right = _key_columns(src, v.entity_keys)
        for f in v.features:
            right[f"__f_{f}"] = src[f].to_numpy()
        right["__m"] = 1
        right = right[right[key_cols].notna().all(axis=1)]

        if v.timestamp_column:
            right["__t"] = to_utc_times(src[v.timestamp_column]).reindex(right.index)
            right = right.dropna(subset=["__t"]).sort_values("__t", kind="mergesort")
            lv = left[has_key].copy()
            lv["__t"] = label_t.reindex(lv.index)
            lv = lv.dropna(subset=["__t"]).sort_values("__t", kind="mergesort")
            tol = pd.Timedelta(seconds=v.ttl_seconds) if v.ttl_seconds else None
            if len(lv) and len(right):
                merged = pd.merge_asof(
                    lv,
                    right,
                    on="__t",
                    by=key_cols,
                    direction="backward",
                    allow_exact_matches=True,
                    tolerance=tol,
                )
            else:
                merged = lv.assign(__m=pd.NA)
        else:
            right = right.drop_duplicates(subset=key_cols, keep="last")
            merged = left[has_key].merge(right, on=key_cols, how="left")
        merged = merged.set_index("__row").reindex(row_ids)
        result.matched[v.view_id] = int(merged["__m"].notna().sum()) if "__m" in merged else 0
        for f in v.features:
            col = f"__f_{f}"
            out[names[v.view_id][f]] = merged[col].to_numpy() if col in merged else None
        result.renamed[v.view_id] = {f: c for f, c in names[v.view_id].items() if f != c}
    result.rows_without_key = len(no_key_rows)
    result.frame = out
    return result
