"""The holdout an LLM candidate is scored on, and the examples it may see.

The split is the engine's own: the same ``train_test_split`` call (stratified on the
target, ``train_size`` and ``session_id`` of the run's setup) on the same repaired
frame, so the rows scored here are the rows the classic models were held out on.
Few-shot examples come from the training side only. The scored sample is drawn once,
with the run's seed, from the holdout only, and is the same for every model.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd
from fastapi import status

from pycaret_server.errors import ApiError
from pycaret_server.llm_vs.prompt import (
    MAX_EXAMPLE_CHARS,
    MAX_LABEL_CHARS,
    MAX_LABELS,
    MAX_ROWS,
    clip,
)

#: Words an average text must have to count as free text rather than a category.
_MIN_WORDS = 4
_MIN_CHARS = 25
_PROBE_ROWS = 500


def detect_text_columns(df: pd.DataFrame, target: str | None) -> list[str]:
    """Columns that hold free text (tickets, reviews, emails), longest first."""
    found: list[tuple[float, str]] = []
    for col in df.columns:
        if col == target:
            continue
        s = df[col]
        if not (pd.api.types.is_object_dtype(s) or pd.api.types.is_string_dtype(s)):
            continue
        vals = s.dropna().astype(str).head(_PROBE_ROWS)
        if len(vals) < 5:
            continue
        mean_chars = float(vals.str.len().mean())
        mean_words = float(vals.str.split().str.len().mean())
        if mean_chars < _MIN_CHARS or mean_words < _MIN_WORDS:
            continue
        if vals.nunique() / len(vals) < 0.3:  # a handful of repeated sentences: a category
            continue
        found.append((mean_chars, str(col)))
    return [name for _, name in sorted(found, reverse=True)]


@dataclass
class Holdout:
    """What a candidate is evaluated on and may learn from."""

    labels: list[str]
    #: Training side: ``text`` / ``label`` (few-shot examples are drawn from here only).
    train: pd.DataFrame
    #: The scored rows (a sample of the holdout): ``text`` / ``label`` plus the raw
    #: feature columns for the classic models, in the original index.
    sample: pd.DataFrame
    holdout_rows: int
    train_rows: int
    seed: int
    train_size: float
    text_column: str
    target: str
    #: Raw feature columns (everything but the target), as the classic pipelines take them.
    feature_columns: list[str]


def setup_split(setup_params: dict[str, Any]) -> tuple[int, float]:
    """``(seed, train_size)`` exactly as the engine reads them."""
    if setup_params.get("fold_groups"):
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "llmvs_group_split_unsupported",
            "LLM candidates need the ordinary random holdout, not a split by groups",
        )
    raw_seed = setup_params.get("session_id")
    seed = int(raw_seed) if isinstance(raw_seed, int) and not isinstance(raw_seed, bool) else 0
    raw = setup_params.get("train_size", 0.7)
    train_size = float(raw) if isinstance(raw, (int, float)) and not isinstance(raw, bool) else 0.7
    return seed, train_size


def engine_split(
    df: pd.DataFrame, target: str, setup_params: dict[str, Any]
) -> tuple[pd.DataFrame, pd.DataFrame, int, float]:
    """``(train, holdout, seed, train_size)`` rows of ``df`` as the engine split them
    (an out-of-time run keeps its most recent rows as the holdout)."""
    from pycaret.core.time_split import holdout_split

    seed, train_size = setup_split(setup_params)
    y = df[target]
    X = df.drop(columns=[target])
    x_train, x_test, _, _, _period = holdout_split(
        X,
        y,
        classification=True,
        train_size=train_size,
        seed=seed,
        fold_strategy=setup_params.get("fold_strategy"),
        time_column=setup_params.get("time_column"),
    )
    return df.loc[x_train.index], df.loc[x_test.index], seed, train_size


def build_holdout(
    df: pd.DataFrame,
    target: str,
    text_column: str,
    setup_params: dict[str, Any],
    max_rows: int,
) -> Holdout:
    """Split like the engine, check the labels, draw the scored sample from the holdout."""
    if text_column not in df.columns or text_column == target:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "llmvs_text_column_unknown",
            f"the text column {str(text_column)[:80]!r} is not in the data",
            column=str(text_column)[:80],
        )
    labels = sorted({str(v) for v in df[target].dropna().unique()})
    if len(labels) > MAX_LABELS or any(len(label) > MAX_LABEL_CHARS for label in labels):
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "llmvs_too_many_labels",
            f"an LLM candidate needs at most {MAX_LABELS} short labels",
            max=MAX_LABELS,
        )
    df = df[df[target].notna()]
    train, test, seed, train_size = engine_split(df, target, setup_params)
    if set(train.index) & set(test.index):
        raise RuntimeError("train and holdout overlap")
    n = max(1, min(int(max_rows), MAX_ROWS, len(test)))
    # One shuffle, then the first n: a smaller cap is always a prefix of a larger one.
    sample = test.sample(frac=1.0, random_state=seed).head(n).sort_index()
    train_frame = pd.DataFrame(
        {"text": train[text_column], "label": train[target].astype(str)}, index=train.index
    )
    sample = sample.assign(
        __text=sample[text_column].map(lambda v: "" if pd.isna(v) else str(v)),
        __label=sample[target].astype(str),
    )
    return Holdout(
        labels=labels,
        train=train_frame,
        sample=sample,
        holdout_rows=len(test),
        train_rows=len(train),
        seed=seed,
        train_size=train_size,
        text_column=text_column,
        target=target,
        feature_columns=[str(c) for c in df.columns if c != target],
    )


def example_pool(h: Holdout, k: int) -> list[tuple[str, str]]:
    """``k`` + a few spare ``(text, label)`` examples from the training side, class by class.

    Round-robin over the labels (shuffled with the run's seed) so every class is shown
    before any is repeated. Only :attr:`Holdout.train` is read here.
    """
    if k <= 0:
        return []
    rng = np.random.default_rng(h.seed)
    usable = h.train[h.train["text"].notna() & (h.train["text"].astype(str).str.strip() != "")]
    by_label: dict[str, list[str]] = {}
    for label in h.labels:
        rows = usable.loc[usable["label"] == label, "text"].astype(str).tolist()
        rng.shuffle(rows)
        by_label[label] = [r for r in rows if len(r) <= 4 * MAX_EXAMPLE_CHARS]
    want = k + 5
    out: list[tuple[str, str]] = []
    i = 0
    while len(out) < want and any(i < len(v) for v in by_label.values()):
        for label in h.labels:
            if i < len(by_label[label]) and len(out) < want:
                out.append((by_label[label][i], label))
        i += 1
    return out


def examples_for(pool: list[tuple[str, str]], k: int, text: str) -> list[tuple[str, str]]:
    """The first ``k`` examples of the pool that are not the text being classified.

    A duplicate of the scored text in the training side would hand the model its answer.
    """
    own = clip(text, 10**6)
    picked = [(t, lab) for t, lab in pool if clip(t, 10**6) != own]
    return picked[:k]
