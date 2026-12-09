"""Fairness at the decision, for lending and fraud models.

Two entry points share one result shape:

* :func:`holdout_decision`: the trial's labelled holdout, scored at the cut-off.
* the production path in ``monitor``: the deployment's recent scored rows.

Protected columns may live in a separate "test-only" data source joined by id
AFTER scoring: they are never added to the frame the model sees.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import numpy as np
import pandas as pd
from fastapi import status
from sqlalchemy.orm import Session

from pycaret_server.errors import ApiError
from pycaret_server.fairness import decision_level as D
from pycaret_server.fairness import metrics as M

SCHEMA = "mymlflow.fairness.decision"
MAX_ATTRIBUTES = 5
LOW_MATCH = 0.8


def _bad(code: str, msg: str, **params: Any) -> ApiError:
    return ApiError(status.HTTP_400_BAD_REQUEST, code, msg, **params)


def load_test_only(db: Session, spec: dict[str, Any], workspace_id: str) -> pd.DataFrame:
    """The test-only table (uploaded data source of this workspace), checked."""
    from pycaret_server.api.plots import _load_dataset_frame

    ds_id = str(spec.get("data_source_id") or "")
    frame = (
        _load_dataset_frame({"data_source_id": ds_id}, db, workspace_id=workspace_id) if ds_id else None
    )
    if frame is None:
        raise ApiError(
            status.HTTP_404_NOT_FOUND,
            "fairness_test_only_not_found",
            "the test-only data source was not found in this workspace or is not an uploaded file",
        )
    id_col = str(spec.get("id_column") or "")
    cols = [str(c) for c in spec.get("columns") or []]
    missing = [c for c in [id_col, *cols] if c not in frame.columns]
    if not id_col or not cols or missing:
        raise _bad(
            "fairness_test_only_column_missing",
            f"the test-only source has no column {', '.join(missing) or 'id_column / columns'}",
            columns=", ".join(missing) or "id_column",
        )
    keys = frame[id_col].astype(str)
    if keys.duplicated().any():
        raise _bad(
            "fairness_test_only_duplicate_ids",
            f"the id column {id_col!r} of the test-only source has repeated ids",
            column=id_col,
        )
    out = frame[[id_col, *cols]].copy()
    out[id_col] = keys
    return out


def attach_test_only(
    keys: pd.Series, ext: pd.DataFrame, spec: dict[str, Any]
) -> tuple[pd.DataFrame, dict[str, Any]]:
    """Columns of ``ext`` looked up by ``keys`` (same order, ``NaN`` when unmatched)."""
    id_col = str(spec["id_column"])
    cols = [str(c) for c in spec["columns"]]
    idx = ext.set_index(id_col)
    k = keys.astype(str)
    got = idx.reindex(k.to_numpy())[cols]
    got.index = keys.index
    matched = int(k.isin(idx.index).sum())
    info = {
        "data_source_id": str(spec.get("data_source_id")),
        "id_column": id_col,
        "columns": cols,
        "matched_rows": matched,
        "match_rate": round(matched / len(k), 4) if len(k) else 0.0,
    }
    return got, info


def join_test_only(
    frame: pd.DataFrame, keys: pd.Series, ext: pd.DataFrame, spec: dict[str, Any]
) -> tuple[pd.DataFrame, dict[str, Any]]:
    """``frame`` plus the test-only columns; a name clash with a frame column is refused."""
    got, info = attach_test_only(keys, ext, spec)
    clash = [c for c in got.columns if c in frame.columns]
    if clash:
        raise _bad(
            "fairness_test_only_column_clash",
            f"the test-only column(s) {', '.join(clash)} already exist in the scored data",
            columns=", ".join(clash),
        )
    out = frame.copy()
    for c in got.columns:
        out[c] = got[c].to_numpy()
    return out, info


def attribute_specs(
    columns: list[dict[str, Any]], custom: list[dict[str, Any]], test_only_cols: set[str]
) -> list[dict[str, Any]]:
    specs: list[dict[str, Any]] = []
    seen: set[str] = set()
    for c in columns:
        name = str(c["column"])
        if name in seen:
            continue
        seen.add(name)
        kind = "test_only" if name in test_only_cols else "dataset"
        specs.append({"column": name, "bins": c.get("bins"), "kind": kind})
    for attr in custom:
        specs.append({"column": str(attr["name"]), "custom": attr, "kind": "custom"})
    return specs[:MAX_ATTRIBUTES]


def _labels(frame: pd.DataFrame, spec: dict[str, Any]) -> tuple[np.ndarray, dict[str, Any]]:
    if spec["kind"] == "custom":
        return D.custom_labels(frame, spec["custom"]), {"kind": "custom_groups"}
    lab, info = M.assign_groups(frame[spec["column"]], spec["column"], spec.get("bins"))
    return lab.to_numpy(dtype=object), info


def assess(
    frame: pd.DataFrame,
    specs: list[dict[str, Any]],
    fav_pred: np.ndarray,
    fav_true: np.ndarray | None,
    known: np.ndarray | None,
    *,
    min_rows: int,
    reference_group: str | None,
    inputs: set[str],
) -> list[dict[str, Any]]:
    out = []
    for spec in specs:
        labels, info = _labels(frame, spec)
        if fav_true is None:
            res = D.decision_metrics(
                labels, fav_pred, None, min_rows=min_rows, reference_group=reference_group
            )
        else:
            kn = known if known is not None else np.ones(len(labels), dtype=bool)
            res = D.decision_metrics_known(
                labels, fav_pred, fav_true, kn, min_rows=min_rows, reference_group=reference_group
            )
        out.append(
            {
                "column": spec["column"],
                "kind": spec["kind"],
                "grouping": info,
                "is_model_input": spec["column"] in inputs and spec["kind"] == "dataset",
                **res,
            }
        )
    return out


def overall(attributes: list[dict[str, Any]]) -> tuple[str, list[dict[str, Any]]]:
    flags: list[dict[str, Any]] = []
    for a in attributes:
        for f in a["summary"]["flags"]:
            flags.append({"attribute": a["column"], **f})
    return D._worst([a["summary"]["status"] for a in attributes]), flags


def warnings_for(
    attributes: list[dict[str, Any]], test_info: dict[str, Any] | None
) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    if test_info and test_info["match_rate"] < LOW_MATCH:
        out.append({"kind": "test_only_low_match", "params": {"match_rate": test_info["match_rate"]}})
    for a in attributes:
        small = [g["value"] for g in a["groups"] if g["small"]]
        if small:
            out.append({"kind": "small_groups", "params": {"attribute": a["column"], "groups": small}})
        if a["summary"]["groups_compared"] < 2:
            out.append({"kind": "no_comparison", "params": {"attribute": a["column"]}})
    return out


def mitigations_for(status_: str, attributes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Advisory kinds only; nothing is applied anywhere."""
    out: list[dict[str, Any]] = []
    if status_ == "flag":
        out.append({"kind": "review_cutoff", "params": {}})
        out.append({"kind": "check_labels", "params": {}})
        out.append({"kind": "human_review", "params": {}})
    if status_ == "inconclusive" or any(a["summary"]["groups_compared"] < 2 for a in attributes):
        out.append({"kind": "collect_more_data", "params": {}})
    return out


def result_envelope(
    *,
    source: str,
    positive_class: str | None,
    favourable: str,
    cutoff: dict[str, Any],
    rows_scored: int,
    min_rows: int,
    test_info: dict[str, Any] | None,
    attributes: list[dict[str, Any]],
) -> dict[str, Any]:
    status_, flags = overall(attributes)
    return {
        "schema": SCHEMA,
        "version": 1,
        "source": source,
        "computed_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "positive_class": positive_class,
        "favourable": favourable,
        "cutoff": {"source": cutoff.get("source"), "threshold": cutoff.get("threshold")},
        "rows_scored": int(rows_scored),
        "min_group_rows": min_rows,
        "four_fifths_limit": D.FOUR_FIFTHS,
        "gap_limit": D.GAP_LIMIT,
        "test_only": test_info,
        "status": status_,
        "flags": flags,
        "attributes": attributes,
        "warnings": warnings_for(attributes, test_info),
        "mitigations": mitigations_for(status_, attributes),
    }


def holdout_decision(
    pipeline: Any,
    df: pd.DataFrame,
    target: str,
    snap: dict[str, Any],
    specs: list[dict[str, Any]],
    *,
    positive_class: str,
    cutoff: dict[str, Any],
    favourable: str,
    inputs: set[str],
    ext: pd.DataFrame | None = None,
    test_spec: dict[str, Any] | None = None,
    min_rows: int = D.MIN_GROUP_ROWS,
    reference_group: str | None = None,
) -> dict[str, Any]:
    from pycaret_server.api.runs import _same_label_space
    from pycaret_server.model_report.facts import _split

    X_test, y_test = _split(df, target, "classification", snap)
    preds = np.asarray(pipeline.predict(X_test))
    truth, pred = _same_label_space(df[target], y_test, preds)
    t_s, p_s = truth.to_numpy(dtype=object), np.asarray(pred, dtype=object)
    y_pos = np.asarray(t_s == positive_class, dtype=bool)
    yes = np.asarray(p_s == positive_class, dtype=bool)
    thr = cutoff.get("threshold")
    if thr is not None:
        yes_t = _yes_at(pipeline, X_test, positive_class, float(thr))
        if yes_t is None:
            cutoff = {"source": "model_default", "threshold": None}
        else:
            yes = yes_t
    fav_pred = yes if favourable == "yes" else ~yes
    fav_true = y_pos if favourable == "yes" else ~y_pos
    frame = X_test
    test_info = None
    if ext is not None and test_spec is not None:
        join_col = str(test_spec.get("join_column") or test_spec["id_column"])
        if join_col not in frame.columns:
            raise _bad(
                "fairness_test_only_column_missing",
                f"the dataset has no column {join_col!r} to join the test-only source",
                columns=join_col,
            )
        frame, test_info = join_test_only(frame, frame[join_col], ext, test_spec)
    attributes = assess(
        frame, specs, fav_pred, fav_true, None, min_rows=min_rows,
        reference_group=reference_group, inputs=inputs,
    )
    return result_envelope(
        source="holdout",
        positive_class=positive_class,
        favourable=favourable,
        cutoff=cutoff,
        rows_scored=len(X_test),
        min_rows=min_rows,
        test_info=test_info,
        attributes=attributes,
    )


def _yes_at(pipeline: Any, X: pd.DataFrame, positive_class: str, thr: float) -> np.ndarray | None:
    """``P(positive) >= thr`` per row, or ``None`` when the model has no probabilities."""
    if not hasattr(pipeline, "predict_proba"):
        return None
    try:
        proba = np.asarray(pipeline.predict_proba(X), dtype=float)
    except Exception:  # noqa: BLE001
        return None
    names = [str(c) for c in getattr(pipeline, "classes_", [])]
    if proba.ndim != 2 or positive_class not in names or proba.shape[1] != len(names):
        return None
    return np.asarray(proba[:, names.index(positive_class)] >= thr, dtype=bool)


def preview_custom_groups(
    df: pd.DataFrame,
    target: str,
    snap: dict[str, Any],
    custom: list[dict[str, Any]],
    *,
    ext: pd.DataFrame | None = None,
    test_spec: dict[str, Any] | None = None,
    min_rows: int = D.MIN_GROUP_ROWS,
) -> list[dict[str, Any]]:
    """How many test rows each user-defined group holds, so rules can be tuned before a run."""
    from pycaret_server.model_report.facts import _split

    frame, _y = _split(df, target, "classification", snap)
    if ext is not None and test_spec is not None:
        join_col = str(test_spec.get("join_column") or test_spec["id_column"])
        if join_col not in frame.columns:
            raise _bad(
                "fairness_test_only_column_missing",
                f"the dataset has no column {join_col!r} to join the test-only source",
                columns=join_col,
            )
        frame, _info = join_test_only(frame, frame[join_col], ext, test_spec)
    out: list[dict[str, Any]] = []
    for attr in custom:
        labels = D.custom_labels(frame, attr)
        groups = [{"label": str(g["label"]), "n": int((labels == g["label"]).sum())} for g in attr["groups"]]
        groups.append({"label": D.OTHER, "n": int((labels == D.OTHER).sum())})
        for g in groups:
            g["small"] = g["n"] < min_rows
        out.append({"name": str(attr["name"]), "rows": len(frame), "groups": groups})
    return out
