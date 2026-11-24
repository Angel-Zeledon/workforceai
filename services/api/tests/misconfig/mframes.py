"""Adversarial but plausible datasets for the misconfiguration matrix.

Every frame is what ``pd.read_csv`` gives the worker for an uploaded file, so
dates stay text, duplicated headers become ``x.1`` and gaps become NaN.
"""

from __future__ import annotations

import io

import numpy as np
import pandas as pd


def csv(df: pd.DataFrame) -> pd.DataFrame:
    buf = io.StringIO()
    df.to_csv(buf, index=False)
    return pd.read_csv(io.StringIO(buf.getvalue()))


def _base(n: int = 60, seed: int = 0) -> tuple[pd.DataFrame, np.ndarray, np.random.Generator]:
    r = np.random.default_rng(seed)
    a, b = r.normal(size=n), r.normal(size=n)
    df = pd.DataFrame({"a": a, "b": b, "c": r.choice(["x", "y", "z"], n)})
    return df, a + 0.5 * b + r.normal(scale=0.3, size=n), r


def _bin(score: np.ndarray) -> np.ndarray:
    return np.where(score > np.median(score), "yes", "no")


# --------------------------------------------------------------- features


def _features(name: str, n: int = 60):  # noqa: C901
    """(frame, score) for a supervised / unsupervised feature shape."""
    df, score, r = _base(n)
    if name == "ok":
        return df, score
    if name.startswith("rows"):
        k = int(name[4:])
        return df.head(k), score[:k]
    if name == "all_categorical":
        return pd.DataFrame({k: r.choice(list("pqrs"), n) for k in "abc"}), score
    if name == "junk_columns":  # all-null, constant, duplicate and ID columns next to one good one
        out = df[["a"]].copy()
        out["empty"] = np.nan
        out["const"] = 5
        out["a_copy"] = out["a"]
        out["id"] = range(1, n + 1)
        out["uuid"] = [f"u-{i:05d}" for i in range(n)]
        return out, score
    if name == "only_useless":  # nothing left once null / constant columns go
        return pd.DataFrame({"empty": [np.nan] * n, "const": [1] * n, "k": ["same"] * n}), score
    if name == "only_id":
        return pd.DataFrame({"id": range(1, n + 1)}), score
    if name == "only_uuid":
        return pd.DataFrame({"uuid": [f"u-{i:05d}" for i in range(n)]}), score
    if name == "number_strings":
        out = df.copy()
        out["price"] = [f"${v:,.2f}" for v in r.uniform(1000, 9000, n)]
        out["pct"] = [f"{v:.0f}%" for v in r.uniform(0, 100, n)]
        out["euro"] = [f"{i},5" for i in range(n)]
        out["some_na"] = [str(i) if i % 4 else "n/d" for i in range(n)]
        return out, score
    if name == "dates_only":
        return pd.DataFrame(
            {
                "day": pd.date_range("2022-01-01", periods=n).strftime("%Y-%m-%d"),
                "when": pd.date_range("2022-01-01", periods=n, freq="5h").astype(str),
            }
        ), score
    if name == "bool_only":
        return pd.DataFrame({k: r.random(n) > 0.5 for k in "abc"}), score
    if name == "inf_huge":
        out = df.copy()
        out["inf"] = r.normal(size=n)
        out.loc[[0, 5], "inf"] = np.inf
        out["huge"] = r.normal(size=n) * 1e300
        out["big"] = r.normal(size=n) * 1e18
        return out, score
    if name == "negative":
        return pd.DataFrame({"a": -np.abs(df["a"]) - 1, "b": -np.abs(df["b"]) * 100}), score
    if name == "collinear":
        out = df[["a", "b"]].copy()
        for i in range(4):
            out[f"a{i}"] = out["a"] * (i + 2)
        out["sum"] = out["a"] + out["b"]
        return out, score
    if name == "wide":
        m = 20
        out = pd.DataFrame(r.normal(size=(m, 60)), columns=[f"f{i}" for i in range(60)])
        return out, (out["f0"] + r.normal(scale=0.3, size=m)).to_numpy()
    if name == "weird_names":
        out = df.copy()
        out["año ñandú"] = r.normal(size=n)
        out["\U0001f600"] = r.normal(size=n)
        out['x[0]<"{a}:b,c'] = r.normal(size=n)
        out[" padded "] = r.normal(size=n)
        out["a "] = r.normal(size=n)
        out["1"] = r.normal(size=n)
        out["precio €"] = r.normal(size=n)
        out.insert(0, "Unnamed: 0", range(n))
        return out, score
    if name == "dup_names":
        out = pd.concat([df[["a"]], df[["b"]].rename(columns={"b": "a"}), df[["c"]]], axis=1)
        return out, score
    if name == "mixed":
        out = df.copy()
        out["m"] = [i if i % 3 else "n/d" for i in range(n)]
        out["m2"] = [True if i % 3 == 0 else ("yes" if i % 3 == 1 else 1) for i in range(n)]
        return out, score
    if name == "leak":
        out = df.copy()
        out["answer"] = score
        return out, score
    if name == "identical_rows":
        return pd.DataFrame({"a": [1.5] * n, "b": ["k"] * n, "c": [0] * n}), score
    if name == "dup_rows":  # two distinct rows repeated, with conflicting answers
        return pd.DataFrame({"a": [0.0, 1.0] * (n // 2), "b": [2.0, 3.0] * (n // 2)}), score
    if name == "one_feature":
        return df[["a"]], score
    if name == "missing_lots":
        out = df.copy()
        for c in out.columns:
            out[c] = out[c].where(r.random(n) > 0.6)
        return out, score
    if name == "free_text":
        words = "great product fast delivery poor quality broke love terrible".split()
        return pd.DataFrame({"t": [" ".join(r.choice(words, 7)) for _ in range(n)]}), score
    if name == "high_card_cat":
        return pd.DataFrame({"city": [f"c{i % 45}" for i in range(n)], "a": df["a"]}), score
    raise KeyError(name)


FEATURES = (
    "ok", "rows3", "rows8", "rows12", "rows20", "all_categorical", "junk_columns", "only_useless",
    "only_id", "only_uuid", "number_strings", "dates_only", "bool_only", "inf_huge", "negative",
    "collinear", "wide", "weird_names", "dup_names", "mixed", "leak", "identical_rows", "dup_rows",
    "one_feature", "missing_lots", "free_text", "high_card_cat",
)  # fmt: skip

CLS_TARGETS = (
    "t_rare", "t_single_member", "t_many", "t_const", "t_one_class", "t_float", "t_float_int",
    "t_nulls", "t_imbalanced", "t_bool", "t_spaces", "t_unique", "t_numlabel", "t_allnull",
    "t_date", "t_noise",
)  # fmt: skip
REG_TARGETS = (
    "t_text", "t_numtext", "t_const", "t_nulls", "t_zeros", "t_negative", "t_huge", "t_tiny",
    "t_counts", "t_two_values", "t_skewed", "t_mostly_const", "t_inf", "t_bool", "t_date",
    "t_allnull", "t_outlier",
)  # fmt: skip


def supervised(task: str, name: str) -> pd.DataFrame:  # noqa: C901
    n = 60
    if name in FEATURES:
        df, score = _features(name)
        df = df.copy().reset_index(drop=True)
        y = pd.Series(_bin(score) if task == "classification" else score)
        if name == "leak" and task == "classification":
            df["answer"] = y.map({"yes": 1, "no": 0})
        df["y"] = y.values
        return csv(df)
    df, s, r = _base(n)
    rank = np.argsort(np.argsort(s))
    out = df.copy()
    dates = pd.Series(pd.date_range("2022-01-01", periods=n)).astype(str)
    if task == "classification":
        y = {
            "t_rare": lambda: np.where(rank > 57, "c", np.where(rank > 28, "b", "a")),
            "t_single_member": lambda: np.where(rank == 59, "c", np.where(rank > 28, "b", "a")),
            "t_many": lambda: np.array([f"k{v // 3}" for v in rank]),
            "t_const": lambda: ["a"] * n,
            "t_one_class": lambda: [("a" if i % 2 else None) for i in range(n)],
            "t_float": lambda: s,
            "t_float_int": lambda: rank // 2,
            "t_nulls": lambda: pd.Series(_bin(s), dtype=object).where(r.random(n) > 0.3),
            "t_imbalanced": lambda: np.where(rank >= 56, 1, 0),
            "t_bool": lambda: s > 0,
            "t_spaces": lambda: [f"{v}{' ' if i % 2 else ''}" for i, v in enumerate(_bin(s))],
            "t_unique": lambda: [f"cust{i}" for i in range(n)],
            "t_numlabel": lambda: np.where(rank > 40, 7, np.where(rank > 20, -3, 1)),
            "t_allnull": lambda: [np.nan] * n,
            "t_date": lambda: dates,
            "t_noise": lambda: np.where(r.random(n) > 0.8, "rare", "common"),
        }[name]()
        out["y"] = y
        return csv(out)

    def _with(i: int, v: float) -> np.ndarray:
        z = s.copy()
        z[i] = v
        return z

    out["y"] = {
        "t_text": lambda: _bin(s),
        "t_numtext": lambda: [f"${v:,.0f}" for v in (s + 10) * 1000],
        "t_const": lambda: [3.0] * n,
        "t_nulls": lambda: pd.Series(s).where(r.random(n) > 0.3),
        "t_zeros": lambda: np.where(s > 0, s, 0.0),
        "t_negative": lambda: s - 10,
        "t_huge": lambda: s * 1e200,
        "t_tiny": lambda: s * 1e-200,
        "t_counts": lambda: np.round(np.abs(s) * 3).astype(int),
        "t_two_values": lambda: (s > 0).astype(int),
        "t_skewed": lambda: np.exp(s * 6),
        "t_mostly_const": lambda: np.where(rank >= 58, 5.0, 0.0),
        "t_inf": lambda: _with(3, np.inf),
        "t_bool": lambda: s > 0,
        "t_date": lambda: dates,
        "t_allnull": lambda: [np.nan] * n,
        "t_outlier": lambda: _with(0, 1e9),
    }[name]()
    return csv(out)


UNSUP = (
    "ok", "row1", "row2", "rows3", "rows8", "rows20", "all_categorical", "junk_columns",
    "only_useless", "only_id", "only_uuid", "number_strings", "dates_only", "bool_only",
    "inf_huge", "negative", "collinear", "wide", "weird_names", "dup_names", "mixed",
    "identical_rows", "dup_rows", "one_feature", "missing_lots", "free_text", "two_blobs",
    "far_outlier",
)  # fmt: skip


def unsupervised(name: str) -> pd.DataFrame:
    if name in ("row1", "row2"):
        return csv(_base()[0].head(int(name[3:])))
    if name == "two_blobs":
        r = np.random.default_rng(0)
        x = np.r_[r.normal(size=(30, 2)), r.normal(size=(30, 2)) + 1000]
        return csv(pd.DataFrame(x, columns=["a", "b"]))
    if name == "far_outlier":
        df = _base()[0][["a", "b"]].copy()
        df.loc[0, "a"] = 1e12
        return csv(df)
    return csv(_features(name)[0])


TS = (
    "ok", "n6", "n15", "n26", "n40", "daily_irregular", "dup_dates", "unsorted", "bad_dates",
    "null_dates", "gaps", "text_target", "numtext_target", "null_target", "null_tail",
    "allnull_target", "const", "zeros", "some_zeros", "negative", "huge", "tiny", "inf_target",
    "no_date", "weekly", "hourly", "yearly", "quarterly", "jump", "intermittent", "exo_text",
    "exo_null", "exo_const", "exo_num", "two_dates", "int_dates", "bool_target", "explosive",
)  # fmt: skip


def time_series(name: str) -> pd.DataFrame:  # noqa: C901
    n = {"n6": 6, "n15": 15, "n26": 26, "n40": 40, "yearly": 40}.get(name, 72)
    r = np.random.default_rng(3)
    t = np.arange(n)
    y = 50 + 0.4 * t + 8 * np.sin(2 * np.pi * t / 12) + r.normal(scale=1, size=n)
    freq = {"weekly": "W", "hourly": "h", "yearly": "YE", "quarterly": "QE"}.get(name, "MS")
    stamps = pd.date_range("2016-01-01", periods=n, freq=freq)
    df = pd.DataFrame({"ds": stamps.strftime("%Y-%m-%d %H:%M"), "y": y})
    if name == "daily_irregular":
        days = np.cumsum(r.integers(1, 9, n))
        df["ds"] = (pd.Timestamp("2020-01-01") + pd.to_timedelta(days, unit="D")).astype(str)
    elif name == "dup_dates":
        df.loc[[4, 9], "ds"] = [df.loc[3, "ds"], df.loc[8, "ds"]]
    elif name == "unsorted":
        df = df.sample(frac=1, random_state=1).reset_index(drop=True)
    elif name == "bad_dates":
        df.loc[2, "ds"] = "soon"
    elif name == "null_dates":
        df.loc[2, "ds"] = None
    elif name == "gaps":
        df = df.drop(index=[10, 11, 12, 30, 41]).reset_index(drop=True)
    elif name == "text_target":
        df["y"] = (["a", "b", "c"] * n)[:n]
    elif name == "numtext_target":
        df["y"] = [f"${v:,.2f}" for v in y * 1000]
    elif name == "null_target":
        df.loc[[3, 20, 21, 50], "y"] = np.nan
    elif name == "null_tail":
        df.loc[n - 8 :, "y"] = np.nan
    elif name == "allnull_target":
        df["y"] = np.nan
    elif name == "const":
        df["y"] = 5.0
    elif name == "zeros":
        df["y"] = 0.0
    elif name == "some_zeros":
        df.loc[::5, "y"] = 0.0
    elif name == "negative":
        df["y"] = -y - 100
    elif name == "huge":
        df["y"] = y * 1e150
    elif name == "tiny":
        df["y"] = y * 1e-150
    elif name == "inf_target":
        df.loc[10, "y"] = np.inf
    elif name == "no_date":
        df = df[["y"]]
    elif name == "jump":
        df.loc[36:, "y"] = df.loc[36:, "y"] + 10000
    elif name == "intermittent":
        df["y"] = np.where(r.random(n) > 0.8, 3.0, 0.0)
    elif name == "exo_text":
        df["promo"] = r.choice(["yes", "no"], n)
    elif name == "exo_null":
        df["temp"] = pd.Series(r.normal(size=n)).where(r.random(n) > 0.4)
        df["empty"] = np.nan
    elif name == "exo_const":
        df["k"] = 1
    elif name == "exo_num":
        df["temp"] = r.normal(size=n)
    elif name == "two_dates":
        df["shipped"] = (stamps + pd.Timedelta(days=3)).astype(str)
    elif name == "int_dates":
        df["ds"] = stamps.year * 100 + stamps.month
    elif name == "bool_target":
        df["y"] = y > 60
    elif name == "explosive":
        df["y"] = np.exp(t / 6.0)
    return csv(df)


def build(task: str, name: str) -> pd.DataFrame:
    if task in ("classification", "regression"):
        return supervised(task, name)
    if task == "time_series":
        return time_series(name)
    return unsupervised(name)


def datasets(task: str) -> tuple[str, ...]:
    if task == "classification":
        return FEATURES + CLS_TARGETS
    if task == "regression":
        return FEATURES + REG_TARGETS
    return TS if task == "time_series" else UNSUP
