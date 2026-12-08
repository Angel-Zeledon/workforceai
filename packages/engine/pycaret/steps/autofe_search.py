"""Automatic feature engineering: propose new columns and measure whether they help.

``propose_candidates`` builds a bounded, deterministic list of candidate
features (each one is a ready-made pipeline step spec). ``evaluate_candidates``
adds each one to the same small pipeline and compares it with the baseline in a
cross-validation on a sample, under a time budget. Because a candidate is a
pipeline step, whatever it learns (a group average, the latest date) is learned
from the training part of each fold only, so the measured gain has no leakage
from the validation rows.

The relevance ranking (which number columns are worth pairing) uses a separate
"scout" slice of the sample, never the rows the gain is measured on.
"""

from __future__ import annotations

import time
import warnings
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from typing import Any

import numpy as np
import pandas as pd

from pycaret.core.errors import ConfigurationError
from pycaret.steps.autofe import onnx_blocker, pair_name, transform_names
from pycaret.steps.dtypes import EMPTY, infer_kind

#: Hard ceilings: a request above them is clamped, never refused.
HARD_MAX_CANDIDATES = 60
HARD_TIME_BUDGET_SECONDS = 600.0
HARD_SAMPLE_ROWS = 100_000

MIN_ROWS = 100
FOLDS = 3
#: Smallest mean gain (in score units) that counts as a change at all.
MIN_GAIN = 0.002

TASKS = ("classification", "regression")


class AutoFeCancelled(Exception):
    """The caller asked to stop; raised by the ``checkpoint`` callback."""


class AutoFeTimeout(Exception):
    """The time budget ran out in the middle of a measurement."""


#: Threads one search may use (the model would otherwise take every core of a shared host).
MAX_THREADS = 2

#: Why each kind of feature can help, in one English sentence (the web localises by kind).
WHY = {
    "date_parts": "Sales, traffic and behaviour often follow the calendar; month, weekday and hour make that visible.",
    "days_since": "How old a row is can matter more than its exact date.",
    "group_stats": "Compares a row with the typical value of its category, which a single row cannot show.",
    "ratio": "Rates (one number per another) often explain the target better than either number alone.",
    "difference": "The gap between two numbers can matter more than each number.",
    "product": "Two numbers can matter together: the effect of one depends on the other.",
    "log_scale": "A long right tail hides differences among most rows; a log or square root spreads them out.",
    "binning": "Groups values into steps, which captures thresholds and non-linear effects.",
    "missing_flag": "Whether a value is missing can itself carry information.",
    "frequency": "How common a category is often says more than the category label.",
    "target_encoding": "Replaces a category with the average outcome seen for it, computed out of fold so it cannot leak.",
    "text_length": "The length of a text is a cheap signal of effort, detail or type.",
}


@dataclass(frozen=True)
class AutoFeLimits:
    """Caps of one search. See the module docs of ``services/api`` for the plan side."""

    sample_rows: int = 20_000
    max_candidates: int = 30
    time_budget_seconds: float = 120.0
    max_columns: int = 200
    #: rows x columns of the sample; a memory proxy (about 8 bytes per cell, a few copies).
    max_cells: int = 4_000_000
    top_numeric: int = 5
    seed: int = 0

    def clamped(self) -> AutoFeLimits:
        return AutoFeLimits(
            sample_rows=int(min(max(self.sample_rows, MIN_ROWS), HARD_SAMPLE_ROWS)),
            max_candidates=int(min(max(self.max_candidates, 1), HARD_MAX_CANDIDATES)),
            time_budget_seconds=float(
                min(max(self.time_budget_seconds, 5.0), HARD_TIME_BUDGET_SECONDS)
            ),
            max_columns=self.max_columns,
            max_cells=self.max_cells,
            top_numeric=int(min(max(self.top_numeric, 2), 8)),
            seed=self.seed,
        )


@dataclass
class Candidate:
    """One proposed feature: the pipeline steps that build it and what it adds."""

    id: str
    kind: str
    title: str
    columns: list[str]
    steps: list[dict[str, Any]]
    new_columns: list[str]
    onnx_supported: bool = True
    onnx_reason: str | None = None
    #: Values the title and explanation interpolate (column names...), for localisation.
    params: dict[str, Any] = field(default_factory=dict)
    #: One sentence on why this kind of feature can help (English; the web localises by kind).
    why: str = ""


@dataclass
class CandidateResult:
    candidate: Candidate
    #: helps | neutral | hurts | skipped | failed
    status: str
    gain: float | None = None
    score: float | None = None
    fold_gains: list[float] = field(default_factory=list)
    better_folds: int = 0
    explanation_code: str = ""
    explanation: str = ""
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["candidate"] = asdict(self.candidate)
        return d


@dataclass
class SearchResult:
    task: str
    metric: str
    baseline_score: float
    baseline_std: float
    candidates: list[CandidateResult]
    combined_ids: list[str]
    combined_gain: float | None
    rows_used: int
    rows_total: int
    elapsed_seconds: float
    stopped_early: bool
    notes: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["candidates"] = [c.to_dict() for c in self.candidates]
        return d


# ---------------------------------------------------------------- data preparation


def infer_task(y: pd.Series) -> str:
    """``classification`` for text/bool/few-valued targets, else ``regression``."""
    if not pd.api.types.is_numeric_dtype(y) or pd.api.types.is_bool_dtype(y):
        return "classification"
    uniq = y.dropna().nunique()
    return "classification" if uniq <= 10 and uniq / max(len(y.dropna()), 1) < 0.05 else "regression"


def _metric_for(task: str, n_classes: int) -> str:
    if task == "regression":
        return "r2"
    return "roc_auc" if n_classes == 2 else "f1_macro"


def prepare(
    df: pd.DataFrame, target: str, task: str, limits: AutoFeLimits
) -> tuple[pd.DataFrame, pd.Series, int, list[dict[str, Any]]]:
    """Validate and sample: returns ``(X, y, rows_total, notes)``.

    Raises :class:`ConfigurationError` with a coded reason when the data
    cannot be searched.
    """
    if target not in df.columns:
        raise ConfigurationError(
            f"the target column {target!r} is not in the data",
            code="autofe_target_missing",
            target=target,
        )
    if task not in TASKS:
        raise ConfigurationError(
            f"automatic feature engineering supports {', '.join(TASKS)}, not {task!r}",
            code="autofe_task_unsupported",
            task=task,
        )
    notes: list[dict[str, Any]] = []
    data = df.loc[df[target].notna()]
    total = len(data)
    if total < MIN_ROWS:
        raise ConfigurationError(
            f"at least {MIN_ROWS} rows with a target value are needed, the data has {total}",
            code="autofe_too_few_rows",
            min_rows=MIN_ROWS,
            rows=total,
        )
    n_cols = data.shape[1] - 1
    if n_cols > limits.max_columns:
        raise ConfigurationError(
            f"the data has {n_cols} columns, the limit is {limits.max_columns}",
            code="autofe_too_big",
            columns=n_cols,
            max_columns=limits.max_columns,
        )
    rows = min(limits.sample_rows, max(limits.max_cells // max(n_cols, 1), 0))
    if rows < MIN_ROWS:
        raise ConfigurationError(
            f"{n_cols} columns leave room for only {rows} rows within the memory cap",
            code="autofe_too_big",
            columns=n_cols,
            max_columns=limits.max_columns,
        )
    if total > rows:
        data = data.sample(n=rows, random_state=limits.seed)
        notes.append({"code": "sampled", "rows": rows, "total": total})
    data = data.reset_index(drop=True)
    y = data[target]
    X = data.drop(columns=[target])  # noqa: N806
    if task == "regression":
        y = pd.to_numeric(y, errors="coerce")
        keep = y.notna()
        X, y = X.loc[keep].reset_index(drop=True), y.loc[keep].reset_index(drop=True)  # noqa: N806
        if len(y) < MIN_ROWS:
            raise ConfigurationError(
                f"at least {MIN_ROWS} rows with a numeric target are needed, found {len(y)}",
                code="autofe_too_few_rows",
                min_rows=MIN_ROWS,
                rows=len(y),
            )
    return X, y, total, notes


# ------------------------------------------------------------------- relevance


def _numeric_matrix(X: pd.DataFrame, cols: list[str]) -> np.ndarray:  # noqa: N803
    m = X[cols].apply(pd.to_numeric, errors="coerce")
    return m.fillna(m.median()).fillna(0.0).to_numpy(dtype=float)


def _mutual_info(values: np.ndarray, y: np.ndarray, task: str, seed: int) -> np.ndarray:
    from sklearn.feature_selection import mutual_info_classif, mutual_info_regression

    fn = mutual_info_classif if task == "classification" else mutual_info_regression
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return np.asarray(fn(values, y, random_state=seed), dtype=float)


def _scout_split(n: int, seed: int) -> tuple[np.ndarray, np.ndarray]:
    order = np.random.default_rng(seed).permutation(n)
    k = max(n // 4, 25)
    return order[:k], order[k:]


# ----------------------------------------------------------------- candidates


def _mk(
    kind: str,
    columns: list[str],
    steps: list[dict[str, Any]],
    new_columns: list[str],
    title_params: dict[str, Any],
    suffix: str,
) -> Candidate:
    blockers = [onnx_blocker(s["type"], s.get("params")) for s in steps]
    reason = next((b for b in blockers if b), None)
    for i, s in enumerate(steps):
        s["id"] = f"autofe_{kind}_{suffix}"[:60] if i == 0 else f"autofe_{kind}_{suffix}_{i}"[:60]
        s["enabled"] = True
    return Candidate(
        id=f"{kind}:{suffix}",
        kind=kind,
        title=kind,
        columns=columns,
        steps=steps,
        new_columns=new_columns,
        onnx_supported=reason is None,
        onnx_reason=reason,
        params=title_params,
        why=WHY.get(kind, ""),
    )


def _slug(*names: str) -> str:
    out = "_".join(names)
    flat = "".join(ch if ch.isalnum() else "_" for ch in out)
    # sklearn rejects step names that contain a double underscore.
    while "__" in flat:
        flat = flat.replace("__", "_")
    return flat[:40]


def propose_candidates(
    X: pd.DataFrame,  # noqa: N803
    y: pd.Series,
    task: str,
    limits: AutoFeLimits,
    scout: np.ndarray | None = None,
) -> list[Candidate]:
    """A bounded, deterministic list of candidate features (best guesses first).

    ``scout`` are the row positions used for the relevance ranking; the
    default takes the same slice :func:`evaluate_candidates` keeps out of its
    cross-validation.
    """
    if scout is None:
        scout, _ = _scout_split(len(X), limits.seed)
    kinds = {c: infer_kind(X[c]) for c in X.columns}
    existing = set(map(str, X.columns))
    n = len(X)

    codes = pd.factorize(y.iloc[scout])[0] if task == "classification" else y.iloc[scout].to_numpy()
    numeric = [c for c, k in kinds.items() if k == "numeric" and X[c].nunique() > 1]
    relevance: dict[str, float] = {}
    if numeric:
        mi = _mutual_info(_numeric_matrix(X.iloc[scout], numeric), np.asarray(codes), task, limits.seed)
        relevance = dict(zip(numeric, mi.tolist(), strict=True))
    top = sorted(numeric, key=lambda c: (-relevance[c], c))[: limits.top_numeric]

    buckets: dict[str, list[Candidate]] = {
        k: []
        for k in (
            "date",
            "missing",
            "group",
            "ratio",
            "difference",
            "product",
            "log",
            "binning",
            "target",
            "frequency",
            "text",
        )
    }

    # Dates: repeating parts, and the age of each row.
    for c in [c for c, k in kinds.items() if k == "datetime"][:3]:
        d = pd.to_datetime(X[c], errors="coerce", format="mixed")
        hourly = bool((d.dt.hour.fillna(0) != 0).any())
        parts = ["year", "month", "dayofweek", "is_weekend"] + (["hour"] if hourly else [])
        cyc = ["month", "dayofweek"] + (["hour"] if hourly else [])
        p1 = {"parts": parts, "cyclical": cyc, "days_since_latest": False}
        from pycaret.steps.autofe import date_feature_names

        buckets["date"].append(
            _mk(
                "date_parts",
                [c],
                [{"type": "date_features", "columns": [c], "params": p1}],
                date_feature_names(c, p1),
                {"column": c},
                _slug(c),
            )
        )
        p2 = {"parts": [], "cyclical": [], "days_since_latest": True}
        buckets["date"].append(
            _mk(
                "days_since",
                [c],
                [{"type": "date_features", "columns": [c], "params": p2}],
                date_feature_names(c, p2),
                {"column": c},
                _slug(c),
            )
        )

    # Missing-value flags where the gaps carry information.
    gaps = []
    for c in X.columns:
        frac = float(X[c].isna().mean())
        if kinds[c] != EMPTY and 0.02 <= frac <= 0.95:
            ind = X[c].isna().astype(float).iloc[scout].to_numpy().reshape(-1, 1)
            score = float(_mutual_info(ind, np.asarray(codes), task, limits.seed)[0])
            gaps.append((score, c))
    for _, c in sorted(gaps, key=lambda t: (-t[0], str(t[1])))[:4]:
        buckets["missing"].append(
            _mk(
                "missing_flag",
                [c],
                [{"type": "missing_indicator", "columns": [c], "params": {}}],
                [f"{c}_was_missing"],
                {"column": c},
                _slug(c),
            )
        )

    # Group statistics: a category, the averages of the most relevant numbers inside it.
    cats = [
        c
        for c, k in kinds.items()
        if k == "categorical" and 2 <= X[c].nunique() <= min(50, max(n // 10, 2))
    ]
    values = top[:3]
    for c in cats[:3]:
        if not values:
            break
        from pycaret.steps.autofe import group_names

        cols = [c, *values]
        buckets["group"].append(
            _mk(
                "group_stats",
                cols,
                [
                    {
                        "type": "group_statistics",
                        "columns": cols,
                        "params": {"by": c, "stats": ["mean", "count"]},
                    }
                ],
                group_names(c, values, ["mean", "count"]),
                {"by": c, "values": ", ".join(values)},
                _slug(c),
            )
        )

    # Ratios and differences of the most relevant pairs.
    pairs = sorted(
        ((a, b) for i, a in enumerate(top) for b in top[i + 1 :]),
        key=lambda p: (-(relevance[p[0]] + relevance[p[1]]), p),
    )
    for a, b in pairs:
        for op, bucket in (
            ("ratio", "ratio"),
            ("difference", "difference"),
            ("product", "product"),
        ):
            buckets[bucket].append(
                _mk(
                    op,
                    [a, b],
                    [{"type": "numeric_combination", "columns": [a, b], "params": {"ops": [op]}}],
                    [pair_name(a, op, b)],
                    {"a": a, "b": b},
                    _slug(a, b),
                )
            )

    # Skewed numbers: a log / square-root version (target-free, so the whole sample can be used).
    skewed = []
    for c in numeric:
        sk = float(pd.to_numeric(X[c], errors="coerce").skew())
        if np.isfinite(sk) and abs(sk) >= 1.0:
            skewed.append((abs(sk), c))
    for _, c in sorted(skewed, key=lambda t: (-t[0], str(t[1])))[:3]:
        buckets["log"].append(
            _mk(
                "log_scale",
                [c],
                [{"type": "numeric_transform", "columns": [c], "params": {"ops": ["log", "sqrt"]}}],
                transform_names([c], ["log", "sqrt"]),
                {"column": c},
                _slug(c),
            )
        )

    # Bins of the most relevant numbers (only those with enough distinct values).
    for c in [c for c in top if X[c].nunique() > 10][:3]:
        buckets["binning"].append(
            _mk(
                "binning",
                [c],
                [{"type": "quantile_binning", "columns": [c], "params": {"n_bins": 5}}],
                [f"{c}_bin"],
                {"column": c},
                _slug(c),
            )
        )

    # Target encoding (out of fold) of mid-sized categories; two-class and number targets only.
    n_classes = int(y.nunique()) if task == "classification" else 0
    if task == "regression" or n_classes == 2:
        mid = [c for c, k in kinds.items() if k == "categorical" and 3 <= X[c].nunique() <= max(n // 5, 3)]
        for c in mid[:2]:
            buckets["target"].append(
                _mk(
                    "target_encoding",
                    [c],
                    [{"type": "target_encoding", "columns": [c], "params": {"smoothing": 10.0}}],
                    [c],
                    {"column": c},
                    _slug(c),
                )
            )

    # Frequency encoding of a category with many values.
    many = [c for c, k in kinds.items() if k == "categorical" and 8 <= X[c].nunique() <= n // 2]
    for c in many[:3]:
        buckets["frequency"].append(
            _mk(
                "frequency",
                [c],
                [{"type": "frequency_encoding", "columns": [c], "params": {}}],
                [c],
                {"column": c},
                _slug(c),
            )
        )

    # Text length.
    texts = [
        c
        for c, k in kinds.items()
        if k == "text"
        or (
            k == "categorical"
            and X[c].dropna().astype(str).str.split().str.len().mean() >= 3
        )
    ]
    for c in texts[:2]:
        buckets["text"].append(
            _mk(
                "text_length",
                [c],
                [{"type": "text_statistics", "columns": [c], "params": {}}],
                [f"{c}_chars", f"{c}_words"],
                {"column": c},
                _slug(c),
            )
        )

    # Round-robin across kinds so a short list or budget still covers every kind.
    out: list[Candidate] = []
    seen: set[str] = set()
    order = [
        "date",
        "group",
        "ratio",
        "target",
        "missing",
        "binning",
        "difference",
        "log",
        "product",
        "frequency",
        "text",
    ]
    while len(out) < limits.max_candidates and any(buckets[k] for k in order):
        for k in order:
            if buckets[k] and len(out) < limits.max_candidates:
                cand = buckets[k].pop(0)
                clash = [c for c in cand.new_columns if c in existing and c not in cand.columns]
                if cand.id in seen or clash:
                    continue
                seen.add(cand.id)
                out.append(cand)
    return out


# ------------------------------------------------------------------ evaluation


def explain(result: CandidateResult, metric: str, baseline: float) -> tuple[str, str]:
    """``(code, English sentence)`` for a measured candidate."""
    if result.status == "skipped":
        return "skipped_budget", "Not measured: the time budget ran out before this one."
    if result.status == "failed":
        return "failed", "It could not be measured on this data."
    after = baseline + (result.gain or 0.0)
    n = len(result.fold_gains)
    base = (
        f"The score went from {baseline:.3f} to {after:.3f} ({(result.gain or 0.0):+.3f}), "
        f"better in {result.better_folds} of {n} test splits."
    )
    if result.status == "helps":
        return "gain_helps", base + " It looks worth keeping."
    if result.status == "hurts":
        return "gain_hurts", base + " It made the model worse, so it is best left out."
    return "gain_neutral", base + " The change is within noise, so it adds little."


def _verdict(gains: list[float]) -> tuple[str, int]:
    mean = float(np.mean(gains))
    spread = float(np.std(gains))
    better = int(sum(g > 0 for g in gains))
    bar = max(MIN_GAIN, 0.5 * spread)
    need = int(np.ceil(len(gains) * 2 / 3))
    if mean > bar and better >= need:
        return "helps", better
    if mean < -bar and (len(gains) - better) >= need:
        return "hurts", better
    return "neutral", better


def _splits(y: np.ndarray, task: str, seed: int) -> list[tuple[np.ndarray, np.ndarray]]:
    from sklearn.model_selection import KFold, StratifiedKFold

    if task == "classification":
        counts = np.bincount(pd.factorize(y)[0])
        if counts.min() >= FOLDS:
            return list(StratifiedKFold(FOLDS, shuffle=True, random_state=seed).split(y, y))
    return list(KFold(FOLDS, shuffle=True, random_state=seed).split(y))


def _model(task: str, seed: int) -> Any:
    from sklearn.ensemble import HistGradientBoostingClassifier, HistGradientBoostingRegressor

    cls = HistGradientBoostingClassifier if task == "classification" else HistGradientBoostingRegressor
    return cls(max_iter=60, learning_rate=0.1, random_state=seed)


def _fold_scores(
    steps: list[dict[str, Any]],
    X: pd.DataFrame,  # noqa: N803
    y: np.ndarray,
    splits: list[tuple[np.ndarray, np.ndarray]],
    task: str,
    metric: str,
    seed: int,
    checkpoint: Callable[[], None],
    over_budget: Callable[[], bool] = lambda: False,
) -> list[float]:
    from sklearn.metrics import get_scorer
    from sklearn.pipeline import Pipeline

    from pycaret.steps.compiler import compile_pipeline_spec

    scorer = get_scorer(metric)
    scores: list[float] = []
    for train, test in splits:
        checkpoint()
        if over_budget():
            raise AutoFeTimeout
        pipe = Pipeline(
            [
                ("prep", compile_pipeline_spec(steps, list(X.columns))),
                ("model", _model(task, seed)),
            ]
        )
        with warnings.catch_warnings(), _thread_cap():
            warnings.simplefilter("ignore")
            pipe.fit(X.iloc[train], y[train])
            scores.append(float(scorer(pipe, X.iloc[test], y[test])))
    return scores


def _thread_cap() -> Any:
    """Limit the BLAS / OpenMP threads of the model fit (a search shares its host)."""
    try:
        from threadpoolctl import threadpool_limits

        return threadpool_limits(limits=MAX_THREADS)
    except Exception:  # noqa: BLE001
        import contextlib

        return contextlib.nullcontext()


def evaluate_candidates(
    X: pd.DataFrame,  # noqa: N803
    y: pd.Series,
    task: str,
    candidates: list[Candidate],
    limits: AutoFeLimits,
    *,
    existing_steps: list[dict[str, Any]] | None = None,
    checkpoint: Callable[[], None] = lambda: None,
    progress: Callable[[int, int, str], None] = lambda done, total, phase: None,
    rows_total: int | None = None,
    notes: list[dict[str, Any]] | None = None,
    clock: Callable[[], float] = time.monotonic,
) -> SearchResult:
    """Measure every candidate against the baseline on the same folds.

    The baseline is ``existing_steps`` (the pipeline as it is now) plus the
    automatic preparation. Raises :class:`AutoFeCancelled` from ``checkpoint``.
    """
    from pycaret.steps.compiler import simulate_schema
    from pycaret.steps.validation import StepValidationError

    started = clock()
    deadline = started + limits.time_budget_seconds
    existing = list(existing_steps or [])
    notes = list(notes or [])
    _, rest = _scout_split(len(X), limits.seed)
    Xcv = X.iloc[rest].reset_index(drop=True)  # noqa: N806
    ycv = y.iloc[rest].reset_index(drop=True)
    if task == "classification":
        yarr = pd.factorize(ycv)[0]
        metric = _metric_for(task, int(yarr.max()) + 1 if len(yarr) else 0)
    else:
        yarr = ycv.to_numpy(dtype=float)
        metric = "r2"
    splits = _splits(yarr, task, limits.seed)

    usable: list[Candidate] = []
    for cand in candidates:
        try:
            simulate_schema([*existing, *cand.steps], list(Xcv.columns))
        except (StepValidationError, KeyError):
            notes.append({"code": "candidate_not_applicable", "id": cand.id})
            continue
        usable.append(cand)

    total = len(usable) + 2
    progress(0, total, "baseline")
    def over() -> bool:
        return clock() > deadline

    try:
        base_scores = _fold_scores(
            existing, Xcv, yarr, splits, task, metric, limits.seed, checkpoint, over
        )
    except AutoFeCancelled:
        raise
    except AutoFeTimeout as exc:
        raise ConfigurationError(
            "the time budget ran out while measuring the starting model; "
            "raise the time budget or use fewer rows",
            code="autofe_baseline_failed",
            reason="the time budget ran out while measuring the starting model",
        ) from exc
    except Exception as exc:  # noqa: BLE001
        raise ConfigurationError(
            f"the baseline model could not be trained: {type(exc).__name__}: {exc}",
            code="autofe_baseline_failed",
            reason=f"{type(exc).__name__}: {exc}"[:300],
        ) from exc
    baseline = float(np.mean(base_scores))
    results: list[CandidateResult] = []
    spent: list[float] = []
    stopped = False
    for i, cand in enumerate(usable, start=1):
        progress(i, total, "candidates")
        typical = float(np.mean(spent)) if spent else 0.0
        if clock() + typical > deadline:
            stopped = True
            r = CandidateResult(cand, "skipped")
            r.explanation_code, r.explanation = explain(r, metric, baseline)
            results.append(r)
            continue
        t0 = clock()
        try:
            scores = _fold_scores(
                [*existing, *cand.steps],
                Xcv,
                yarr,
                splits,
                task,
                metric,
                limits.seed,
                checkpoint,
                over,
            )
            gains = [s - b for s, b in zip(scores, base_scores, strict=True)]
            status, better = _verdict(gains)
            r = CandidateResult(
                cand,
                status,
                gain=float(np.mean(gains)),
                score=float(np.mean(scores)),
                fold_gains=[float(g) for g in gains],
                better_folds=better,
            )
        except AutoFeCancelled:
            raise
        except AutoFeTimeout:
            stopped = True
            r = CandidateResult(cand, "skipped")
        except Exception as exc:  # noqa: BLE001
            r = CandidateResult(cand, "failed", error=f"{type(exc).__name__}: {exc}"[:300])
        spent.append(clock() - t0)
        r.explanation_code, r.explanation = explain(r, metric, baseline)
        results.append(r)

    helpful = [r for r in results if r.status == "helps"]
    combined_gain: float | None = None
    combined_ids: list[str] = []
    if len(helpful) >= 2:
        progress(total - 1, total, "combined")
        typical = float(np.mean(spent)) if spent else 0.0
        if clock() + typical * 2 <= deadline:
            combined_ids = [r.candidate.id for r in helpful]
            steps = [*existing, *[s for r in helpful for s in r.candidate.steps]]
            try:
                scores = _fold_scores(
                    steps, Xcv, yarr, splits, task, metric, limits.seed, checkpoint, over
                )
                combined_gain = float(np.mean([s - b for s, b in zip(scores, base_scores, strict=True)]))
            except AutoFeCancelled:
                raise
            except AutoFeTimeout:
                combined_ids = []
                stopped = True
                notes.append({"code": "combined_skipped_budget"})
            except Exception:  # noqa: BLE001
                combined_ids = []
                notes.append({"code": "combined_failed"})
        else:
            stopped = True
            notes.append({"code": "combined_skipped_budget"})
    elif len(helpful) == 1:
        combined_ids = [helpful[0].candidate.id]
        combined_gain = helpful[0].gain
    progress(total, total, "done")
    return SearchResult(
        task=task,
        metric=metric,
        baseline_score=baseline,
        baseline_std=float(np.std(base_scores)),
        candidates=results,
        combined_ids=combined_ids,
        combined_gain=combined_gain,
        rows_used=len(X),
        rows_total=rows_total if rows_total is not None else len(X),
        elapsed_seconds=float(clock() - started),
        stopped_early=stopped,
        notes=notes,
    )


def search(
    df: pd.DataFrame,
    target: str,
    task: str | None = None,
    limits: AutoFeLimits | None = None,
    *,
    existing_steps: list[dict[str, Any]] | None = None,
    kinds: list[str] | None = None,
    checkpoint: Callable[[], None] = lambda: None,
    progress: Callable[[int, int, str], None] = lambda done, total, phase: None,
    rows_total: int | None = None,
) -> SearchResult:
    """Prepare, propose and evaluate in one call (what the API job runs).

    ``rows_total`` is the size of the whole dataset when ``df`` is already a
    sample of it (the API reads a sample so the full table never sits in memory).
    """
    lim = (limits or AutoFeLimits()).clamped()
    if task is None:
        task = infer_task(df[target]) if target in df.columns else "classification"
    progress(0, 1, "preparing")
    X, y, total, notes = prepare(df, target, task, lim)  # noqa: N806
    if rows_total and rows_total > total:
        total = rows_total
        if not any(n.get("code") == "sampled" for n in notes):
            notes.append({"code": "sampled", "rows": len(X), "total": total})
    checkpoint()
    cands = propose_candidates(X, y, task, lim)
    if kinds:
        cands = [c for c in cands if c.kind in kinds]
    return evaluate_candidates(
        X,
        y,
        task,
        cands,
        lim,
        existing_steps=existing_steps,
        checkpoint=checkpoint,
        progress=progress,
        rows_total=total,
        notes=notes,
    )


#: Candidate kinds, in the order the list shows them.
KINDS = (
    "date_parts",
    "days_since",
    "group_stats",
    "ratio",
    "target_encoding",
    "missing_flag",
    "binning",
    "difference",
    "log_scale",
    "product",
    "frequency",
    "text_length",
)
