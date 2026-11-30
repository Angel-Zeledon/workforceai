"""Synthetic copy of a table: same columns and types, none of the real rows.

Built with numpy, pandas and scipy only. Per column, by what it holds:

``numeric``
    Gaussian copula over ranks: each column keeps its own distribution (the
    empirical quantile function) and the columns keep their rank correlations
    (normal scores, Cholesky with a repair when the matrix is not positive
    definite). Integers stay integers, decimals keep their number of places,
    the share of missing values is kept.
``category`` / ``boolean``
    Sampled by frequency, and *through the same copula*: the categories are
    ordered by the numeric column they relate to most and treated as an
    ordinal latent variable, so "premium customers pay more" survives. Values
    seen fewer than ``min_count`` times are folded into ``other`` (a rare value
    can identify a person).
``datetime``
    Uniform between the first and last date; the text format is kept; sorted
    when the source is.
``id`` / ``email`` / ``name`` / ``text`` / ``high_card``
    Replaced by fake tokens (``id_000012``, ``user12@example.com``, ``Person
    12`` ...). Nothing from the source column is ever copied. ``high_card``
    (many different short values) keeps how often values repeat, with
    invented labels.
``constant``
    Stays constant when it is a number, a boolean or a date; a constant text column
    becomes the neutral token ``constant_value`` (its one value could be an e-mail or a name).

Leak guards: an integer column whose values are almost all different and spread evenly
(national ids, phone and account numbers, whatever the column is called) is an identifier
and is replaced by a fresh sequence; tails of numeric columns are clipped to the inner
quantiles so the real minimum and maximum never reappear; a text column that is nearly
constant gets neutral labels. Work is bounded: columns, cells and a time budget.

This hides rows; it is **not** a formal privacy guarantee (no differential
privacy). The web app says so.
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from typing import Any

import numpy as np
import pandas as pd

#: Latent columns in the copula; the rest are sampled independently.
MAX_COPULA_COLUMNS = 200
#: Rows used to estimate correlations.
CORR_SAMPLE_ROWS = 50_000
#: Most categories kept per categorical column (rest becomes ``other``).
MAX_CATEGORIES = 50
#: Numeric columns a categorical column is compared with to choose its order.
MAX_ORDER_COLUMNS = 50
#: Share of one value above which a text column is "nearly constant".
NEAR_CONSTANT = 0.95

_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_ISO_DATE = re.compile(r"^\d{4}-\d{1,2}-\d{1,2}")
_SLASH_DATE = re.compile(r"^\d{1,2}[/.]\d{1,2}[/.]\d{2,4}")
_ID_NAME = re.compile(r"(^|[_\s-])(id|uuid|guid|key|ref|sku|code|número|numero)$|^id[_\s-]", re.I)
_PERSON_NAME = re.compile(
    r"^(first|last|full|user|customer|client|person|contact|owner|employee)?[_\s-]?"
    r"(name|nombre|apellido|surname)$",
    re.I,
)
_PHONE = re.compile(r"phone|tel[eé]fono|mobile|celular|fax", re.I)
_ADDRESS = re.compile(r"address|direcci[oó]n|street|calle", re.I)


class SyntheticError(ValueError):
    """The table cannot be copied (no usable columns, too few rows)."""

    def __init__(self, code: str, message: str, **params: Any) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.params = params


@dataclass
class Synthesis:
    frame: pd.DataFrame
    #: column -> how it was generated (see the module docstring).
    kinds: dict[str, str] = field(default_factory=dict)


# ------------------------------------------------------------ classification


def _looks_like_dates(strs: pd.Series) -> bool:
    sample = strs.head(500)
    pat_ok = sample.map(lambda v: bool(_ISO_DATE.match(v) or _SLASH_DATE.match(v))).mean()
    if pat_ok < 0.95:
        return False
    parsed = pd.to_datetime(sample, errors="coerce", format="mixed")
    return bool(parsed.notna().mean() >= 0.95)


def _evenly_spread(values: np.ndarray) -> bool:
    """True when the values look uniformly spread over their range (ids, phone numbers)."""
    from scipy.stats import kstest

    lo, hi = float(values.min()), float(values.max())
    if hi <= lo:
        return False
    return bool(kstest(values, "uniform", args=(lo, hi - lo)).statistic < 0.15)


def classify_column(series: pd.Series, name: str) -> str:
    """How a column is generated (see the module docstring)."""
    nn = series.dropna()
    if len(nn) == 0:
        return "constant"
    nunique = int(nn.nunique())
    if nunique == 1:
        return "constant"
    ratio = nunique / len(nn)
    if pd.api.types.is_bool_dtype(series):
        return "category"
    if pd.api.types.is_datetime64_any_dtype(series):
        return "datetime"
    if pd.api.types.is_numeric_dtype(series):
        integer_valued = bool((nn.astype(float) % 1 == 0).all())
        if integer_valued and len(nn) >= 20:
            if ratio >= 0.95 and _ID_NAME.search(str(name)):
                return "id_num"
            # Whatever its name: nearly all different and evenly spread is an identifier.
            if ratio >= 0.9 and _evenly_spread(nn.to_numpy(dtype=float)):
                return "id_num"
        return "numeric"
    strs = nn.astype(str)
    if _looks_like_dates(strs):
        return "datetime_str"
    email_share = strs.head(500).map(lambda v: bool(_EMAIL.match(v))).mean()
    if email_share >= 0.8:
        return "email"
    avg_len = float(strs.str.len().mean())
    avg_words = float(strs.str.split().str.len().mean())
    if _PERSON_NAME.search(str(name).strip()) and ratio >= 0.3:
        return "name"
    if _PHONE.search(str(name)) and ratio >= 0.5:
        return "phone"
    if _ADDRESS.search(str(name)) and ratio >= 0.5:
        return "address"
    if ratio >= 0.9 and len(nn) >= 20:
        return "text" if avg_words >= 3 else "id"
    if avg_len > 40 or (avg_words >= 4 and ratio > 0.3):
        return "text"
    if nunique > MAX_CATEGORIES:
        return "high_card"
    return "category"


# ------------------------------------------------------------------ copula


def _normal_scores(values: np.ndarray) -> np.ndarray:
    """Rank-based normal scores of a 1-d array (NaN stays NaN, ties share a rank)."""
    from scipy.stats import norm, rankdata

    out = np.full(len(values), np.nan)
    ok = ~np.isnan(values)
    m = int(ok.sum())
    if m:
        out[ok] = norm.ppf((rankdata(values[ok], method="average") - 0.5) / m)
    return out


def _nearest_psd_corr(c: np.ndarray) -> np.ndarray:
    c = np.nan_to_num(c, nan=0.0)
    c = (c + c.T) / 2
    np.fill_diagonal(c, 1.0)
    w, v = np.linalg.eigh(c)
    if w.min() >= 1e-6:
        return c
    w = np.clip(w, 1e-6, None)
    fixed = (v * w) @ v.T
    d = np.sqrt(np.diag(fixed))
    fixed = fixed / np.outer(d, d)
    np.fill_diagonal(fixed, 1.0)
    return fixed


def _decimals(values: np.ndarray) -> int:
    """Decimal places the (float) values use, up to 6."""
    sample = values[~np.isnan(values)][:1000]
    best = 0
    for v in sample:
        text = f"{v:.6f}".rstrip("0")
        best = max(best, len(text.split(".")[1]) if "." in text else 0)
        if best >= 6:
            break
    return best


@dataclass
class _Numeric:
    sorted_vals: np.ndarray
    null_rate: float
    integer: bool
    discrete: bool
    decimals: int
    dtype: Any
    clip: tuple[float, float] = (0.0, 1.0)


@dataclass
class _Categorical:
    labels: list[Any]  # ordered
    cum: np.ndarray  # cumulative probability per label
    null_rate: float
    dtype: Any


def _fold_rare(s: pd.Series, min_count: int) -> pd.Series:
    counts = s.value_counts()
    keep = counts[counts >= min_count]
    if len(keep) > MAX_CATEGORIES:
        keep = keep.iloc[: MAX_CATEGORIES - 1]
    if len(keep) == len(counts):
        return s
    return s.where(s.isin(keep.index) | s.isna(), "other")


def _min_count(n: int) -> int:
    return 5 if n >= 500 else 2 if n >= 50 else 1


def _quantile(sorted_vals: np.ndarray, u: np.ndarray, discrete: bool) -> np.ndarray:
    return np.quantile(sorted_vals, u, method="inverted_cdf" if discrete else "linear")


# ------------------------------------------------------------------ tokens


def _slug(name: str) -> str:
    return (re.sub(r"[^a-z0-9]+", "_", str(name).lower()).strip("_") or "col")[:12]


def _tokens(kind: str, name: str, n: int, rng: np.random.Generator) -> np.ndarray:
    idx = np.arange(1, n + 1)
    if kind == "email":
        return np.array([f"user{i}@example.com" for i in idx], dtype=object)
    if kind == "name":
        return np.array([f"Person {i:05d}" for i in idx], dtype=object)
    if kind == "phone":
        return np.array([f"+1-555-01{i % 10000:04d}" for i in idx], dtype=object)
    if kind == "address":
        return np.array([f"{i} Example Street" for i in idx], dtype=object)
    if kind == "text":
        return np.array([f"synthetic text {i:06d}" for i in idx], dtype=object)
    return np.array([f"{_slug(name)}_{i:06d}" for i in idx], dtype=object)


# -------------------------------------------------------------------- main


def check_limits(
    columns: int,
    rows: int,
    *,
    max_columns: int | None = None,
    max_cells: int | None = None,
) -> None:
    """Raise a coded :class:`SyntheticError` when the copy would be too wide or too big."""
    if max_columns is None or max_cells is None:
        from pycaret_server.config import get_settings

        s = get_settings()
        max_columns = s.synthetic_max_columns if max_columns is None else max_columns
        max_cells = s.synthetic_max_cells if max_cells is None else max_cells
    if columns > max_columns:
        raise SyntheticError(
            "synthetic_too_many_columns",
            f"the data has {columns} columns; a synthetic copy supports at most {max_columns}",
            columns=columns,
            cap=max_columns,
        )
    cells = columns * rows
    if cells > max_cells:
        raise SyntheticError(
            "synthetic_too_many_cells",
            f"the copy would have {cells} cells, more than the {max_cells} allowed",
            cells=cells,
            cap=max_cells,
        )


def synthesize(
    df: pd.DataFrame,
    rows: int,
    *,
    seed: int | None = None,
    min_source_rows: int = 10,
    max_columns: int | None = None,
    max_cells: int | None = None,
    time_budget: float | None = None,
) -> Synthesis:
    """A synthetic table with ``rows`` rows shaped like ``df`` (see the module docstring).

    ``max_columns`` / ``max_cells`` / ``time_budget`` (seconds) default to the server
    settings; going over raises a coded :class:`SyntheticError`.
    """
    check_limits(df.shape[1], rows, max_columns=max_columns, max_cells=max_cells)
    if time_budget is None:
        from pycaret_server.config import get_settings

        time_budget = get_settings().synthetic_time_budget_seconds
    deadline = time.monotonic() + time_budget

    def tick() -> None:
        if time.monotonic() > deadline:
            raise SyntheticError(
                "synthetic_time_exceeded",
                "generating the copy took too long; try fewer rows or columns",
            )

    if rows < 1:
        raise SyntheticError("synthetic_rows_invalid", "ask for at least one row")
    n = len(df)
    if n < min_source_rows or df.shape[1] == 0:
        raise SyntheticError(
            "synthetic_source_too_small",
            f"the data source needs at least {min_source_rows} rows to learn from",
            min_rows=min_source_rows,
        )
    rng = np.random.default_rng(seed)
    df = df.replace([np.inf, -np.inf], np.nan)
    kinds = {str(c): classify_column(df[c], str(c)) for c in df.columns}
    minc = _min_count(n)

    numerics: dict[str, _Numeric] = {}
    cats: dict[str, _Categorical] = {}
    z_cols: dict[str, np.ndarray] = {}  # latent normal scores (source rows)

    # numeric first: their scores order the categoricals
    for c in df.columns:
        name = str(c)
        if kinds[name] != "numeric":
            continue
        s = df[c]
        vals = pd.to_numeric(s, errors="coerce").to_numpy(dtype=float)
        ok = ~np.isnan(vals)
        integer = bool((vals[ok] % 1 == 0).all()) if ok.any() else False
        distinct = int(len(np.unique(vals[ok]))) if ok.any() else 0
        q = 0.01 if int(ok.sum()) >= 200 else 0.05
        numerics[name] = _Numeric(
            sorted_vals=np.sort(vals[ok]),
            null_rate=float(1 - ok.mean()),
            integer=integer,
            # Few distinct values (age, a count): sample the real levels. Many: interpolate.
            discrete=distinct <= 20 or (integer and distinct <= 0.5 * max(1, int(ok.sum()))),
            decimals=0 if integer else _decimals(vals),
            dtype=s.dtype,
            # Never reproduce the real extremes (the one outlier is the most identifying row).
            clip=(q, 1 - q) if distinct > 20 else (0.0, 1.0),
        )
        tick()
        z_cols[name] = _normal_scores(vals)

    order_candidates = [n for n in z_cols if n in numerics][:MAX_ORDER_COLUMNS]
    for c in df.columns:
        name = str(c)
        if kinds[name] not in ("category", "high_card"):
            continue
        s = df[c]
        if kinds[name] == "high_card":
            # same repetition structure, invented labels
            codes, uniques = pd.factorize(s)
            order = np.argsort(-np.bincount(codes[codes >= 0], minlength=len(uniques)), kind="stable")
            remap = np.empty(len(uniques), dtype=int)
            remap[order] = np.arange(len(uniques))
            labels_src = np.array([f"{_slug(name)}_{i + 1:04d}" for i in range(len(uniques))], dtype=object)
            work = pd.Series(np.where(codes >= 0, labels_src[remap[np.clip(codes, 0, None)]], None), index=s.index)
            work = work.where(codes >= 0, np.nan)
            dtype = object
        else:
            work = _fold_rare(s.astype(object).where(s.notna(), np.nan), minc)
            dtype = s.dtype
            counts0 = work.value_counts()
            if (
                not pd.api.types.is_bool_dtype(s)
                and len(counts0) > 1
                and counts0.iloc[0] / counts0.sum() >= NEAR_CONSTANT
            ):
                # One value in nearly every row: neutral labels, the value itself may be personal.
                work = work.map({lab: f"category_{i + 1}" for i, lab in enumerate(counts0.index)})
        counts = work.value_counts()
        labels = list(counts.index)
        probs = counts.to_numpy(dtype=float)
        # order by the numeric column this variable relates to most
        best: np.ndarray | None = None
        best_eta = 0.0
        tick()
        for zname in order_candidates:
            z = z_cols[zname]
            sel = work.notna().to_numpy() & ~np.isnan(z)
            if sel.sum() < 10:
                continue
            means = pd.Series(z[sel]).groupby(work.to_numpy()[sel]).mean()
            w = counts.reindex(means.index).to_numpy(dtype=float)
            eta = float(np.average(means.to_numpy() ** 2, weights=w))
            if eta > best_eta:
                best_eta, best = eta, means.reindex(labels).fillna(0.0).to_numpy()
        if best is not None and best_eta > 1e-3:
            order = np.argsort(best, kind="stable")
            labels = [labels[i] for i in order]
            probs = probs[order]
        cum = np.cumsum(probs) / probs.sum()
        cats[name] = _Categorical(
            labels=labels, cum=cum, null_rate=float(work.isna().mean()), dtype=dtype
        )
        # latent score of each source row: midpoint of its category's probability band
        lo = np.concatenate([[0.0], cum[:-1]])
        mid = {lab: (lo[i] + cum[i]) / 2 for i, lab in enumerate(labels)}
        from scipy.stats import norm

        u = work.map(mid).to_numpy(dtype=float)
        z_cols[name] = norm.ppf(u)

    # ---- sample the latent (copula) variables
    latent = list(z_cols)[:MAX_COPULA_COLUMNS]
    independent = [c for c in z_cols if c not in latent]
    out: dict[str, Any] = {}
    if latent:
        zmat = pd.DataFrame({c: z_cols[c] for c in latent})
        if len(zmat) > CORR_SAMPLE_ROWS:
            zmat = zmat.sample(CORR_SAMPLE_ROWS, random_state=int(rng.integers(2**31)))
        corr = _nearest_psd_corr(zmat.corr(min_periods=5).to_numpy())
        chol = np.linalg.cholesky(corr)
        gauss = rng.standard_normal((rows, len(latent))) @ chol.T
    else:
        gauss = np.empty((rows, 0))
    from scipy.special import ndtr

    def latent_u(name: str) -> np.ndarray:
        if name in latent:
            return ndtr(gauss[:, latent.index(name)])
        return rng.random(rows)

    for name in [*latent, *independent]:
        tick()
        u = latent_u(name)
        if name in numerics:
            spec = numerics[name]
            lo_q, hi_q = spec.clip
            x = _quantile(spec.sorted_vals, lo_q + u * (hi_q - lo_q), spec.discrete)
            if spec.integer:
                x = np.rint(x)
            else:
                x = np.round(x, spec.decimals)
            col = pd.Series(x)
            if spec.null_rate > 0:
                col = col.mask(rng.random(rows) < spec.null_rate)
            if spec.integer:
                col = col.astype("Int64") if spec.null_rate > 0 else col.astype("int64")
            out[name] = col
        else:
            cat = cats[name]
            idx = np.minimum(np.searchsorted(cat.cum, u, side="right"), len(cat.labels) - 1)
            col = pd.Series(np.array(cat.labels, dtype=object)[idx])
            if cat.null_rate > 0:
                col = col.mask(rng.random(rows) < cat.null_rate)
            if pd.api.types.is_bool_dtype(cat.dtype) and cat.null_rate == 0:
                col = col.astype(bool)
            out[name] = col

    # ---- the columns that do not go through the copula
    for c in df.columns:
        name = str(c)
        kind = kinds[name]
        s = df[c]
        if name in out:
            continue
        null_rate = float(s.isna().mean())
        if kind == "constant":
            vals = s.dropna()
            keep = (
                pd.api.types.is_numeric_dtype(s)
                or pd.api.types.is_bool_dtype(s)
                or pd.api.types.is_datetime64_any_dtype(s)
            )
            value = (vals.iloc[0] if keep else "constant_value") if len(vals) else np.nan
            out[name] = pd.Series([value] * rows)
            continue
        if kind == "id_num":
            col = pd.Series(np.arange(1, rows + 1))
        elif kind in ("datetime", "datetime_str"):
            dt = pd.to_datetime(s, errors="coerce", format="mixed") if kind == "datetime_str" else s
            ok = dt.dropna()
            lo, hi = ok.min().value, ok.max().value
            ns = rng.integers(lo, hi + 1, rows, endpoint=False) if hi > lo else np.full(rows, lo)
            if dt.dropna().is_monotonic_increasing:
                ns = np.sort(ns)
            gen = pd.to_datetime(ns)
            date_only = bool((ok == ok.dt.normalize()).all())
            if date_only:
                gen = gen.normalize()
            if kind == "datetime":
                col = pd.Series(gen)
            else:
                col = pd.Series(gen.strftime("%Y-%m-%d" if date_only else "%Y-%m-%d %H:%M:%S"))
        else:
            col = pd.Series(_tokens(kind, name, rows, rng))
        if null_rate > 0 and kind != "id_num":
            col = col.mask(rng.random(rows) < null_rate)
        out[name] = col

    frame = pd.DataFrame({str(c): out[str(c)] for c in df.columns})
    return Synthesis(frame=frame, kinds=kinds)
