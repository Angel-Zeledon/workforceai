"""Out-of-core profile of a partitioned dataset.

Two passes, one part in memory at a time. Pass 1 gathers mergeable facts per
column: count, missing, min / max, sum and sum of squares (mean, std), the most
frequent values (bounded counter) and a K-minimum-values sketch for the number
of distinct values. Pass 2 fills fixed-width histograms between the global
min and max. Everything merges exactly except the distinct count (an estimate,
flagged as such) and the top values (exact while a column has at most
``TOP_TRACK`` distinct values, else approximate).

:func:`column_stats` is the thin, stable interface other features (data
validation, drift) can call instead of loading the table.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from pycaret_server.scale.store import PartitionedDataset, iter_frames

KMV_K = 1024
TOP_TRACK = 2000
TOP_SHOW = 10
HIST_BINS = 20
_MAX_HASH = float(2**64)


@dataclass
class _ColAcc:
    name: str
    kind: str = "text"  # number | text | bool | date
    count: int = 0
    missing: int = 0
    minimum: float | None = None
    maximum: float | None = None
    total: float = 0.0
    total_sq: float = 0.0
    numeric_n: int = 0
    min_text: str | None = None
    max_text: str | None = None
    top: dict[Any, int] = field(default_factory=dict)
    top_overflow: bool = False
    kmv: np.ndarray = field(default_factory=lambda: np.empty(0, dtype=np.uint64))
    hist: list[int] | None = None

    # ---------------------------------------------------------------- merge

    def add(self, s: Any) -> None:
        import pandas as pd

        self.count += int(len(s))
        nulls = s.isna()
        self.missing += int(nulls.sum())
        v = s[~nulls]
        if not len(v):
            return
        if pd.api.types.is_bool_dtype(v):
            self.kind = "bool"
        elif pd.api.types.is_numeric_dtype(v):
            self.kind = "number"
        elif pd.api.types.is_datetime64_any_dtype(v):
            self.kind = "date"
        if self.kind == "number":
            arr = v.to_numpy(dtype="float64", na_value=np.nan)
            arr = arr[np.isfinite(arr)]
            if arr.size:
                lo, hi = float(arr.min()), float(arr.max())
                self.minimum = lo if self.minimum is None else min(self.minimum, lo)
                self.maximum = hi if self.maximum is None else max(self.maximum, hi)
                self.total += float(arr.sum())
                self.total_sq += float(np.square(arr).sum())
                self.numeric_n += int(arr.size)
        elif self.kind == "date":
            if getattr(v.dt, "tz", None) is not None:
                v = v.dt.tz_convert("UTC").dt.tz_localize(None)
            ts = v.to_numpy(dtype="datetime64[ns]").astype("int64").astype("float64")
            lo, hi = float(ts.min()), float(ts.max())
            self.minimum = lo if self.minimum is None else min(self.minimum, lo)
            self.maximum = hi if self.maximum is None else max(self.maximum, hi)
        else:
            txt = v.astype(str)
            lo, hi = str(txt.min()), str(txt.max())
            self.min_text = lo if self.min_text is None else min(self.min_text, lo)
            self.max_text = hi if self.max_text is None else max(self.max_text, hi)
        self._add_top(v)
        self._add_kmv(v)

    def _add_top(self, v: Any) -> None:
        if self.top_overflow and self.kind == "number":
            return
        counts = v.value_counts(dropna=True)
        for key, n in counts.head(TOP_TRACK).items():
            k = key.item() if hasattr(key, "item") else key
            self.top[k] = self.top.get(k, 0) + int(n)
        if len(counts) > TOP_TRACK or len(self.top) > TOP_TRACK:
            self.top_overflow = True
            keep = sorted(self.top.items(), key=lambda kv: -kv[1])[:TOP_TRACK]
            self.top = dict(keep)

    def _add_kmv(self, v: Any) -> None:
        import pandas as pd

        hashes = pd.util.hash_pandas_object(v.astype(str), index=False).to_numpy(dtype=np.uint64)
        merged = np.unique(np.concatenate([self.kmv, hashes]))
        self.kmv = merged[:KMV_K]

    # ---------------------------------------------------------------- output

    def distinct(self) -> tuple[int, bool]:
        """``(count, exact)`` from the KMV sketch."""
        n = int(self.kmv.size)
        if n < KMV_K:
            return n, True
        kth = float(self.kmv[-1]) / _MAX_HASH
        return int(round((KMV_K - 1) / kth)) if kth > 0 else n, False

    def result(self) -> dict[str, Any]:
        distinct, exact = self.distinct()
        present = self.count - self.missing
        out: dict[str, Any] = {
            "name": self.name,
            "type": self.kind,
            "count": self.count,
            "missing": self.missing,
            "missing_pct": round(100.0 * self.missing / self.count, 3) if self.count else 0.0,
            "distinct": distinct,
            "distinct_exact": exact,
        }
        if self.kind == "number" and self.numeric_n:
            mean = self.total / self.numeric_n
            var = max(0.0, self.total_sq / self.numeric_n - mean * mean)
            out.update(
                {
                    "min": self.minimum,
                    "max": self.maximum,
                    "mean": mean,
                    "std": math.sqrt(var),
                }
            )
        elif self.kind == "date" and self.minimum is not None:
            import pandas as pd

            out.update(
                {
                    "min": str(pd.Timestamp(int(self.minimum))),
                    "max": str(pd.Timestamp(int(self.maximum or self.minimum))),
                }
            )
        elif self.min_text is not None:
            out.update({"min": self.min_text, "max": self.max_text})
        top = sorted(self.top.items(), key=lambda kv: (-kv[1], str(kv[0])))[:TOP_SHOW]
        out["top_values"] = [
            {"value": _plain(k), "count": n, "pct": round(100.0 * n / present, 3) if present else 0}
            for k, n in top
        ]
        out["top_values_exact"] = not self.top_overflow
        if self.hist is not None:
            out["histogram"] = {
                "min": self.minimum,
                "max": self.maximum,
                "counts": self.hist,
            }
        return out


def _plain(v: Any) -> Any:
    if isinstance(v, (str, int, float, bool)) or v is None:
        if isinstance(v, float) and not math.isfinite(v):
            return None
        return v
    return str(v)


def profile(
    ds: PartitionedDataset,
    columns: list[str] | None = None,
    *,
    histograms: bool = True,
    batch_rows: int | None = None,
) -> dict[str, Any]:
    """The profile of ``ds`` computed part by part (see module doc)."""
    names = columns or ds.column_names
    acc = {n: _ColAcc(n) for n in names}
    for frame in iter_frames(ds, names, batch_rows):
        for n in names:
            if n in frame.columns:
                acc[n].add(frame[n])
    if histograms:
        nums = [a for a in acc.values() if a.kind == "number" and a.minimum is not None]
        for a in nums:
            a.hist = [0] * HIST_BINS
        if nums:
            for frame in iter_frames(ds, [a.name for a in nums], batch_rows):
                for a in nums:
                    _hist_add(a, frame[a.name])
    return {
        "rows": ds.rows,
        "columns": [acc[n].result() for n in names],
        "partitions": len(ds.parts),
        "truncated": ds.truncated,
        "method": "out_of_core",
    }


def _hist_add(a: _ColAcc, s: Any) -> None:
    arr = s.to_numpy(dtype="float64", na_value=np.nan)
    arr = arr[np.isfinite(arr)]
    if not arr.size or a.hist is None:
        return
    lo, hi = float(a.minimum or 0.0), float(a.maximum or 0.0)
    if hi <= lo:
        a.hist[0] += int(arr.size)
        return
    counts, _ = np.histogram(arr, bins=HIST_BINS, range=(lo, hi))
    a.hist = [x + int(y) for x, y in zip(a.hist, counts, strict=True)]


def column_stats(ds: PartitionedDataset, columns: list[str] | None = None) -> dict[str, dict]:
    """``{column: stats}`` without histograms: the interface for validation and drift."""
    res = profile(ds, columns, histograms=False)
    return {c["name"]: c for c in res["columns"]}


def class_counts(ds: PartitionedDataset, column: str) -> dict[Any, int]:
    """Exact value counts of one (target) column, part by part; nulls under ``None``."""
    out: dict[Any, int] = {}
    for frame in iter_frames(ds, [column]):
        s = frame[column]
        for key, n in s.value_counts(dropna=False).items():
            k = None if key is None or (isinstance(key, float) and math.isnan(key)) else key
            k = k.item() if hasattr(k, "item") else k
            out[k] = out.get(k, 0) + int(n)
    return out
