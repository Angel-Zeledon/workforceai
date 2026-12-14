"""Generated datasets for the Studio combination bug-bash.

Every frame is round-tripped through CSV text (``csv_roundtrip``) so it has the
dtypes an uploaded CSV has: dates stay strings, duplicate headers become
``name`` / ``name.1``, empty cells become NaN, a boolean column with gaps is
``object``.

A *profile* is a plain dict (JSON-serialisable, so repro fixtures are
self-contained)::

    {"n": 120, "seed": 0, "features": ["num1", "cat_low"],
     "target": "bin", "target_name": "y"}

``target`` is one of ``TARGETS``, ``None`` (unsupervised) or ``"ts"`` (a time
series; see ``_build_ts`` for its ``ts_shape`` options).
"""

from __future__ import annotations

import io
from typing import Any

import numpy as np
import pandas as pd

VOCAB = (
    "great product fast delivery poor quality broke after week love it would buy again "
    "terrible support never works excellent value cheap cheerful solid build average"
).split()

FEATURES = (
    "num1", "num2", "int_cnt", "num_miss", "cat_low", "cat_high", "cat_rare", "cat_miss",
    "flag", "flag_miss", "date", "datetime", "text", "allnull", "const", "const_cat",
    "num_dup", "weird name (%)", "num_as_str", "neg_num", "huge_num", "inf_num",
    "año ñandú", "\U0001f600", " padded ", "cat ü", "yes_no", "unique_str", "mixed", "euro",
)  # fmt: skip

TARGETS = (
    "bin", "multi", "str_bin", "str_multi", "imbalanced", "one_sample", "reg", "reg_int",
    "target_missing", "target_allnull", "target_const", "reg_missing", "reg_const", "bin_bool",
)  # fmt: skip

UNSEEN = "UNSEEN_LEVEL_XYZ"
_NO_UNSEEN = ("date", "datetime", "text", "num_as_str")


def _feature(name: str, n: int, rng: np.random.Generator, base: np.ndarray) -> pd.Series:
    if name == "num1":
        return pd.Series(base)
    if name == "num2":
        return pd.Series(rng.uniform(0, 100, n))
    if name == "int_cnt":
        return pd.Series(rng.integers(0, 20, n))
    if name == "num_miss":
        s = pd.Series(rng.normal(size=n))
        s[rng.random(n) < 0.2] = np.nan
        return s
    if name == "cat_low":
        return pd.Series(rng.choice(["a", "b", "c"], n))
    if name == "cat_high":
        return pd.Series([f"id{i % max(2, n // 2)}" for i in range(n)])
    if name == "cat_rare":
        s = pd.Series(["common"] * n, dtype=object)
        for i in range(min(3, n)):
            s[i] = f"rare{i}"
        return s
    if name == "cat_miss":
        s = pd.Series(rng.choice(["x", "y", "z"], n), dtype=object)
        s[rng.random(n) < 0.2] = np.nan
        return s
    if name == "flag":
        return pd.Series(rng.random(n) > 0.5)
    if name == "flag_miss":
        s = pd.Series(rng.random(n) > 0.5, dtype=object)
        s[rng.random(n) < 0.2] = np.nan
        return s
    if name == "date":
        return pd.Series(pd.date_range("2020-01-01", periods=n, freq="D").strftime("%Y-%m-%d"))
    if name == "datetime":
        return pd.Series(
            pd.date_range("2020-01-01 08:00", periods=n, freq="7h").strftime("%Y-%m-%d %H:%M:%S")
        )
    if name == "text":
        return pd.Series([" ".join(rng.choice(VOCAB, 5)) for _ in range(n)])
    if name == "allnull":
        return pd.Series([np.nan] * n)
    if name == "const":
        return pd.Series([7.0] * n)
    if name == "const_cat":
        return pd.Series(["same"] * n)
    if name in ("num_dup", "weird name (%)"):
        return pd.Series(rng.normal(size=n))
    if name == "num_as_str":
        return pd.Series([str(int(v)) for v in rng.integers(0, 50, n)])
    if name == "neg_num":
        return pd.Series(-np.abs(rng.normal(size=n)) - 1)
    if name == "huge_num":
        return pd.Series(rng.normal(size=n) * 1e12)
    if name in ("año ñandú", "\U0001f600", " padded "):
        return pd.Series(rng.normal(size=n))
    if name == "cat ü":
        return pd.Series(rng.choice(["sí", "nó", "日本"], n))
    if name == "yes_no":
        return pd.Series(rng.choice(["Yes", "No"], n))
    if name == "unique_str":
        return pd.Series([f"row-{i:06d}" for i in range(n)])
    if name == "mixed":
        return pd.Series([i if i % 3 else "n/d" for i in range(n)], dtype=object)
    if name == "euro":
        return pd.Series([f"{i},50" for i in range(n)])
    if name == "inf_num":
        s = pd.Series(rng.normal(size=n))
        s[0] = np.inf
        return s
    raise KeyError(name)


def _target(kind: str, n: int, rng: np.random.Generator, base: np.ndarray) -> pd.Series:
    noise = rng.normal(scale=0.5, size=n)
    score = base + noise
    tert = np.digitize(score, np.quantile(score, [1 / 3, 2 / 3]))
    if kind == "bin":
        return pd.Series((score > 0).astype(int))
    if kind == "bin_bool":
        return pd.Series(score > 0)
    if kind == "multi":
        return pd.Series(tert)
    if kind == "str_bin":
        return pd.Series(np.where(score > 0, "yes", "no"))
    if kind == "str_multi":
        return pd.Series(np.array(["setosa", "versicolor", "virginica"])[tert])
    if kind == "imbalanced":
        y = np.zeros(n, dtype=int)
        y[np.argsort(-score)[: max(1, n // 20)]] = 1
        return pd.Series(y)
    if kind == "one_sample":
        y = (score > np.median(score)).astype(int)
        y[int(np.argmax(score))] = 2  # exactly one row of class 2
        return pd.Series(y)
    if kind in ("reg", "reg_missing"):
        y = pd.Series(2 * base + noise)
        if kind == "reg_missing":
            y[rng.random(n) < 0.1] = np.nan
        return y
    if kind == "reg_int":
        return pd.Series(np.round(3 * base + 10 + noise).astype(int))
    if kind == "reg_const":
        return pd.Series([3.0] * n)
    if kind == "target_missing":
        s = pd.Series((score > 0).astype(float))
        s[rng.random(n) < 0.1] = np.nan
        return s
    if kind == "target_allnull":
        return pd.Series([np.nan] * n)
    if kind == "target_const":
        return pd.Series([1] * n)
    raise KeyError(kind)


def csv_roundtrip(df: pd.DataFrame) -> pd.DataFrame:
    """Give ``df`` the dtypes an uploaded CSV has."""
    buf = io.StringIO()
    df.to_csv(buf, index=False)
    return pd.read_csv(io.StringIO(buf.getvalue()))


def build_frame(profile: dict[str, Any]) -> pd.DataFrame:
    """Build the (CSV-typed) frame a profile describes."""
    n = int(profile.get("n", 120))
    rng = np.random.default_rng(int(profile.get("seed", 0)))
    kind = profile.get("target")
    if kind == "ts":
        return _build_ts(profile, n, rng)
    base = rng.normal(size=n)
    out = pd.DataFrame(index=range(n))
    for name in profile.get("features") or []:
        s = _feature(name, n, rng, base)
        # "num_dup" re-uses the name "num1": a CSV with a duplicated header.
        out[name] = s.values
    if "num_dup" in (profile.get("features") or []):
        out = out.rename(columns={"num_dup": "num1"}) if "num1" not in out else _dup_header(out)
    if kind:
        out[profile.get("target_name", "y")] = _target(kind, n, rng, base).values
    return csv_roundtrip(out)


def _dup_header(df: pd.DataFrame) -> pd.DataFrame:
    cols = ["num1" if c == "num_dup" else c for c in df.columns]
    out = df.copy()
    out.columns = cols
    return out


def _build_ts(profile: dict[str, Any], n: int, rng: np.random.Generator) -> pd.DataFrame:
    t = np.arange(n)
    y = 10 + 0.1 * t + 3 * np.sin(2 * np.pi * t / 12) + rng.normal(scale=0.3, size=n)
    out = pd.DataFrame({"y": y})
    shape = profile.get("ts_shape", "ok")
    if shape != "no_date":
        out.insert(0, "ds", pd.date_range("2020-01-01", periods=n, freq="MS").strftime("%Y-%m-%d"))
    if shape == "const":
        out["y"] = 5.0
    if shape == "missing":
        out.loc[[3, 7, 8], "y"] = np.nan
    if shape == "dup_dates" and n > 5:
        out.loc[4, "ds"] = out.loc[3, "ds"]
    if shape == "irregular":
        ds = pd.Series(pd.to_datetime(out["ds"]))
        out["ds"] = (ds + pd.to_timedelta(rng.integers(0, 9, n), unit="D")).dt.strftime("%Y-%m-%d")
    if shape == "bad_dates":
        out.loc[2, "ds"] = "not a date"
    if shape == "null_dates":
        out.loc[2, "ds"] = None
    if shape == "unsorted":
        out = out.sample(frac=1.0, random_state=1).reset_index(drop=True)
    if shape == "neg":
        out["y"] = -np.abs(out["y"]) - 1
    if shape == "str_target":
        out["y"] = (["a", "b"] * n)[:n]
    for f in profile.get("features") or []:
        out[f] = _feature(f, n, rng, rng.normal(size=n)).values
    return csv_roundtrip(out)


def predict_rows(profile: dict[str, Any], train: pd.DataFrame, *, mode: str) -> pd.DataFrame:
    """New rows (no target) to score. ``mode``: ``fresh`` (same distribution),
    ``unseen`` (every categorical is a never-seen level), ``nan`` (one missing
    numeric value per column)."""
    if profile.get("target") == "ts":
        return pd.DataFrame()
    p = dict(profile, n=6, seed=int(profile.get("seed", 0)) + 101, target=None)
    fresh = build_frame(p)
    tgt = profile.get("target_name", "y")
    cols = [c for c in train.columns if c != tgt and c in fresh.columns]
    fresh = fresh[cols].copy()
    for c in cols:
        if mode == "unseen" and fresh[c].dtype == object and c not in _NO_UNSEEN:
            fresh[c] = UNSEEN
        elif mode == "nan" and (
            pd.api.types.is_float_dtype(fresh[c]) or pd.api.types.is_integer_dtype(fresh[c])
        ):
            fresh[c] = fresh[c].astype(float)
            fresh.loc[fresh.index[0], c] = np.nan
        elif mode == "mistyped" and pd.api.types.is_numeric_dtype(fresh[c]):
            fresh[c] = "hello"
    if mode == "missing" and cols:
        fresh = fresh.drop(columns=cols[0])
    elif mode == "extra":
        fresh["zz extra"] = "x"
        fresh[tgt] = 0
    elif mode == "reordered":
        fresh = fresh[cols[::-1]]
    elif mode == "onerow":
        fresh = fresh.head(1)
    return fresh
