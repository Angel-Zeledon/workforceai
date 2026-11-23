"""Misconfiguration matrix: every algorithm x adversarial data / settings (opt-in).

    python services/api/tests/misconfig/matrix.py --groups data --tasks classification \
        --out results.jsonl [--only substr] [--timeout 45]
    python services/api/tests/misconfig/matrix.py --summary results.jsonl [--detail CRASH]

One *unit* is one algorithm on one dataset with one configuration, driven through
the production path (spec gate, data checks, ``dispatch_run``,
``execute_trial_job``, artifact load + serving predict), reusing the bug-bash
``World``. Outcomes:

OK       trained, finite metrics, sane predictions (or the oddity carries a note)
HANDLED  refused or failed with a machine-readable code
CRASH    raw exception text, no code
WRONG    "succeeded" with a nonsense result and no note saying so
HANG     no result inside the time limit

A single worker process runs at a time; a hung unit is recorded and the worker
restarted on the rest, so a run can be resumed.
"""

from __future__ import annotations

import argparse
import collections
import json
import math
import os
import subprocess
import sys
import time
import warnings
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
BUGBASH = HERE.parent / "bugbash"
for p in (BUGBASH, HERE):
    sys.path.insert(0, str(p))
warnings.filterwarnings("ignore")
os.environ.setdefault("PYTHONWARNINGS", "ignore")
for var in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "LOKY_MAX_CPU_COUNT"):
    os.environ.setdefault(var, "1")

import mframes  # noqa: E402

SUPERVISED = ("classification", "regression")
TASKS = ("classification", "regression", "clustering", "anomaly", "time_series")
FAST = {
    "classification": ("lr", "dt", "knn", "lightgbm"),
    "regression": ("lr", "dt", "knn", "lightgbm"),
    "clustering": ("kmeans", "dbscan"),
    "anomaly": ("iforest", "knn"),
    "time_series": ("naive", "ets", "lr_cds_dt"),
}


CDS = ("lr_cds_dt", "knn_cds_dt", "rf_cds_dt", "lightgbm_cds_dt")
TS_CORE = (
    "ok", "n15", "n26", "gaps", "null_target", "huge", "inf_target", "const", "exo_text",
    "daily_irregular",
)  # fmt: skip

# ------------------------------------------------------------------ units


def catalogue(task: str) -> list[Any]:
    from pycaret.api.catalogue import model_cards
    from pycaret.core.tasks import TaskType

    return model_cards(TaskType(task))


def unit(group: str, task: str, data: str, model: str, **extra: Any) -> dict[str, Any]:
    tag = extra.pop("tag", "")
    uid = "|".join(x for x in (group, task[:4], data, model, tag) if x)
    return {"id": uid, "group": group, "task": task, "data": data, "model": model, **extra}


def units_data(tasks: tuple[str, ...]) -> list[dict[str, Any]]:
    out = []
    for task in tasks:
        models = [c.id for c in catalogue(task)]
        for data in mframes.datasets(task):
            for m in models:
                # The regression-based forecasters share one data path: the
                # whole family runs on the decisive datasets, four on the rest.
                if m.endswith("_cds_dt") and m not in CDS and data not in TS_CORE:
                    continue
                out.append(unit("data", task, data, m))
    return out


def _extremes(card: Any) -> list[Any]:
    kind = getattr(card.kind, "value", str(card.kind))
    if kind == "int":
        return [-1, 0, 1, 100000]
    if kind == "float":
        return [-1.0, 0.0, 1.0, 1e9]
    if kind == "enum":
        return list(card.choices or [])
    if kind == "bool":
        return [not bool(card.default)]
    return []


def units_params(tasks: tuple[str, ...]) -> list[dict[str, Any]]:
    from pycaret.api.catalogue import model_card
    from pycaret.core.tasks import TaskType

    out = []
    for task in tasks:
        for c in catalogue(task):
            if c.id.endswith("_cds_dt") and c.id not in CDS:
                continue
            card = model_card(TaskType(task), c.id)
            for p in card.hyperparameters if card else []:
                for v in _extremes(p):
                    out.append(
                        unit("params", task, "ok", c.id, params={p.name: v}, tag=f"{p.name}={v}")
                    )
    return out


PAIRS: list[tuple[str, str, dict[str, Any]]] = [
    ("classification", "lr", {"penalty": "l1"}),
    ("classification", "lr", {"penalty": "l1", "solver": "lbfgs"}),
    ("classification", "lr", {"penalty": "elasticnet", "solver": "saga"}),
    ("classification", "lr", {"penalty": "l2", "solver": "liblinear"}),
    ("classification", "lr", {"penalty": None, "solver": "liblinear"}),
    ("classification", "lr", {"class_weight": {"maybe": 3}}),
    ("classification", "lr", {"class_weight": "heavy"}),
    ("classification", "svm", {"loss": "log_loss", "penalty": "elasticnet", "l1_ratio": 5}),
    ("classification", "svm", {"learning_rate": "constant", "eta0": 0.0}),
    ("classification", "svm", {"early_stopping": True, "validation_fraction": 0.001}),
    ("classification", "rbfsvm", {"kernel": "poly", "degree": 50}),
    ("classification", "rbfsvm", {"kernel": "precomputed"}),
    ("classification", "knn", {"n_neighbors": 500}),
    ("classification", "knn", {"n_neighbors": 35}),
    ("classification", "knn", {"metric": "mahalanobis"}),
    ("classification", "dt", {"max_depth": 0}),
    ("classification", "dt", {"min_samples_split": 1}),
    ("classification", "dt", {"max_features": 900}),
    ("classification", "dt", {"min_samples_leaf": 500}),
    ("classification", "rf", {"bootstrap": False, "oob_score": True}),
    ("classification", "rf", {"max_samples": 5.0}),
    ("classification", "mlp", {"learning_rate_init": -1.0}),
    ("classification", "mlp", {"hidden_layer_sizes": [0]}),
    ("classification", "mlp", {"hidden_layer_sizes": "100"}),
    ("classification", "mlp", {"early_stopping": True, "validation_fraction": 0.001}),
    ("classification", "gbc", {"learning_rate": 0.0}),
    ("classification", "gbc", {"learning_rate": -0.5}),
    ("classification", "gbc", {"subsample": 3.0}),
    ("classification", "gbc", {"learning_rate": 1e6}),
    ("classification", "ada", {"learning_rate": 1e12}),
    ("classification", "lda", {"solver": "svd", "shrinkage": "auto"}),
    ("classification", "qda", {"reg_param": 7.0}),
    ("classification", "nb", {"priors": [0.2, 0.2]}),
    ("classification", "xgboost", {"learning_rate": -1.0}),
    ("classification", "xgboost", {"early_stopping_rounds": 5}),
    ("classification", "xgboost", {"max_depth": -3}),
    ("classification", "xgboost", {"booster": "gblinear", "tree_method": "hist"}),
    ("classification", "lightgbm", {"num_leaves": 1}),
    ("classification", "lightgbm", {"learning_rate": -1.0}),
    ("classification", "lightgbm", {"min_child_samples": 5000}),
    ("classification", "lightgbm", {"boosting_type": "rf"}),
    ("classification", "catboost", {"depth": 40}),
    ("classification", "catboost", {"learning_rate": -1.0}),
    ("classification", "catboost", {"early_stopping_rounds": 5}),
    ("regression", "knn", {"n_neighbors": 500}),
    ("regression", "lasso", {"alpha": 1e6}),
    ("regression", "lasso", {"alpha": -1.0}),
    ("regression", "en", {"l1_ratio": 4.0}),
    ("regression", "ridge", {"alpha": -5.0}),
    ("regression", "ridge", {"solver": "lbfgs", "positive": False}),
    ("regression", "huber", {"epsilon": 0.5}),
    ("regression", "omp", {"n_nonzero_coefs": 50}),
    ("regression", "lar", {"n_nonzero_coefs": 0}),
    ("regression", "ransac", {"min_samples": 0.0}),
    ("regression", "ransac", {"max_trials": 0}),
    ("regression", "svm", {"C": 0.0}),
    ("regression", "svm", {"epsilon": 1e9}),
    ("regression", "gbr", {"loss": "quantile", "alpha": 2.0}),
    ("regression", "gbr", {"learning_rate": 1e9}),
    ("regression", "rf", {"criterion": "poisson"}),
    ("regression", "dt", {"criterion": "poisson"}),
    ("regression", "dt", {"max_depth": 0}),
    ("regression", "mlp", {"solver": "sgd", "learning_rate_init": 1000.0}),
    ("regression", "par", {"C": 0.0}),
    ("regression", "kr", {"kernel": "poly", "degree": 30}),
    ("regression", "lightgbm", {"objective": "poisson"}),
    ("regression", "xgboost", {"objective": "reg:gamma"}),
    ("regression", "xgboost", {"objective": "reg:squaredlogerror"}),
    ("regression", "catboost", {"loss_function": "Poisson"}),
    ("clustering", "kmeans", {"n_clusters": 500}),
    ("clustering", "kmeans", {"n_clusters": 1}),
    ("clustering", "kmeans", {"n_clusters": 0}),
    ("clustering", "kmeans", {"n_clusters": 59}),
    ("clustering", "hclust", {"n_clusters": 500}),
    ("clustering", "hclust", {"linkage": "ward", "metric": "manhattan"}),
    ("clustering", "sc", {"n_clusters": 500}),
    ("clustering", "birch", {"threshold": 1000.0}),
    ("clustering", "birch", {"n_clusters": 500}),
    ("clustering", "dbscan", {"eps": 1e-9}),
    ("clustering", "dbscan", {"eps": 1e9}),
    ("clustering", "dbscan", {"min_samples": 500}),
    ("clustering", "optics", {"min_samples": 500}),
    ("clustering", "optics", {"min_samples": 1}),
    ("clustering", "ap", {"damping": 0.1}),
    ("clustering", "ap", {"max_iter": 1}),
    ("clustering", "meanshift", {"bandwidth": 1e9}),
    ("clustering", "meanshift", {"bandwidth": 1e-9}),
    ("anomaly", "iforest", {"contamination": 0.9}),
    ("anomaly", "iforest", {"contamination": 0.0}),
    ("anomaly", "knn", {"n_neighbors": 500}),
    ("anomaly", "lof", {"n_neighbors": 500}),
    ("anomaly", "cof", {"n_neighbors": 500}),
    ("anomaly", "abod", {"n_neighbors": 500}),
    ("anomaly", "sod", {"n_neighbors": 500, "ref_set": 600}),
    ("anomaly", "pca", {"n_components": 50}),
    ("anomaly", "cluster", {"n_clusters": 500}),
    ("anomaly", "histogram", {"n_bins": 0}),
    ("anomaly", "mcd", {"support_fraction": 2.0}),
    ("anomaly", "svm", {"nu": 2.0}),
    ("anomaly", "knn", {"contamination": 0.6}),
    ("time_series", "snaive", {"sp": 500}),
    ("time_series", "snaive", {"sp": 0}),
    ("time_series", "naive", {"strategy": "seasonal"}),
    ("time_series", "polytrend", {"degree": 60}),
    ("time_series", "arima", {"order": [50, 2, 50]}),
    ("time_series", "arima", {"seasonal_order": [1, 1, 1, 60]}),
    ("time_series", "ets", {"seasonal": "mul", "sp": 60}),
    ("time_series", "exp_smooth", {"seasonal": "mul", "sp": 1}),
    ("time_series", "theta", {"sp": 100}),
    ("time_series", "stlf", {"sp": 1}),
    ("time_series", "croston", {"smoothing": 5.0}),
    ("time_series", "lr_cds_dt", {"window_length": 500}),
    ("time_series", "lr_cds_dt", {"window_length": 0}),
    ("time_series", "rf_cds_dt", {"sp": 500}),
    ("time_series", "lr_cds_dt", {"degree": 40}),
]


def units_pairs(tasks: tuple[str, ...]) -> list[dict[str, Any]]:
    out = []
    for task, model, params in PAIRS:
        if task not in tasks:
            continue
        for data in ("ok",) + (("t_rare",) if task == "classification" else ()):
            tag = json.dumps(params, sort_keys=True)
            out.append(unit("pairs", task, data, model, params=params, tag=tag))
    return out


def units_cv(tasks: tuple[str, ...]) -> list[dict[str, Any]]:
    out = []
    for task in tasks:
        if task in SUPERVISED:
            strategies = ["kfold", "groupkfold"]
            strategies += (
                ["stratifiedkfold", "stratifiedgroupkfold"] if task == "classification" else []
            )
            datas = ["ok", "rows12", "rows20", "t_nulls"]
            datas += ["t_rare", "t_imbalanced", "t_many"] if task == "classification" else []
            datas += ["t_mostly_const", "t_two_values"] if task == "regression" else []
            for data in datas:
                for fold in (None, 2, 10, 20, 500, 1, 0, -3, 2.5):
                    for st in strategies:
                        grp = {"fold_groups": "c"} if "group" in st else {}
                        v = {"fold_strategy": st, **grp}
                        if fold is not None:
                            v["fold"] = fold
                        for m in ("lr", "lightgbm"):
                            out.append(
                                unit(
                                    "cv", task, data, m, validation=v, tag=f"{st}-{fold}", fold=None
                                )
                            )
            for g in ("missing", "y", "const", "id", "a", "empty", ""):
                st = "groupkfold"
                v = {"fold_strategy": st, "fold_groups": g, "fold": 3}
                out.append(unit("cv", task, "junk_columns", "lr", validation=v, tag=f"group-{g}"))
            out.append(
                unit(
                    "cv", task, "ok", "lr",
                    validation={"fold_strategy": "timeseries", "fold": 3}, tag="timeseries",
                )
            )  # fmt: skip
        elif task == "time_series":
            for data in ("ok", "n26", "n15", "n6", "yearly", "no_date"):
                for fh in (1, 6, 12, 24, 100, 500, 0, 1000, 2.5):
                    for fold in (2, 10):
                        for st in ("expanding", "sliding") if fh == 6 else ("expanding",):
                            f = {"fh": fh, "fold": fold, "fold_strategy": st}
                            for m in ("naive", "lr_cds_dt"):
                                out.append(
                                    unit("cv", task, data, m, forecast=f, tag=f"{fh}-{fold}-{st}")
                                )
            for dc in ("nope", "y", "ds", "shipped", ""):
                for data in ("two_dates", "int_dates", "ok"):
                    f = {"fh": 3, "fold": 2, "date_column": dc}
                    out.append(unit("cv", task, data, "naive", forecast=f, tag=f"date-{dc}"))
    return out


def units_tuning(tasks: tuple[str, ...]) -> list[dict[str, Any]]:
    out = []
    blocks: list[dict[str, Any]] = [
        {"method": "random", "n_iter": 3, "folds": 2},
        {"method": "grid", "folds": 2},
        {"method": "random", "n_iter": 100000},
        {"method": "random", "n_iter": 0},
        {"method": "random", "folds": 1},
        {"method": "random", "n_iter": 3, "folds": 20},
        {"method": "optuna", "n_trials": 2, "folds": 2, "timeout": 30},
        {"method": "optuna", "timeout": 0},
        {"method": "genetic"},
        {"method": "random", "n_iter": "ten"},
    ]
    for task in tasks:
        for c in catalogue(task):
            for i, b in enumerate(blocks):
                if i not in (0, 6) and c.id not in FAST[task]:
                    continue
                for data in ("ok", "rows12") if i in (0, 5) else ("ok",):
                    out.append(unit("tuning", task, data, c.id, tuning=b, tag=f"b{i}"))
    return out


def units_steps(tasks: tuple[str, ...]) -> list[dict[str, Any]]:
    """Steps that cannot work on this data, with a fast model."""
    out = []

    def st(kind: str, cols: list[str], **params: Any) -> dict[str, Any]:
        return {"id": "s1", "type": kind, "columns": cols, "params": params, "enabled": True}

    cases: list[tuple[str, str, dict[str, Any]]] = [
        ("pca>cols", "ok", st("pca", ["a", "b"], n_components=9)),
        ("pca>rows", "wide", st("pca", [f"f{i}" for i in range(60)], n_components=50)),
        ("pca0", "ok", st("pca", ["a", "b"], n_components=0)),
        ("tfidf-empty", "bool_only", st("tfidf", ["a"])),
        ("tfidf-stop", "free_text", st("tfidf", ["t"], min_df=500)),
        ("tfidf-one", "free_text", st("tfidf", ["t"], max_features=1)),
        ("bow-cat", "ok", st("bag_of_words", ["c"])),
        ("svdtext", "free_text", st("svd_text_features", ["t"], n_components=500)),
        ("target-enc-id", "only_uuid", st("target_encoding", ["uuid"])),
        ("ohe-id", "only_uuid", st("one_hot_encoding", ["uuid"])),
        ("ohe-highcard", "high_card_cat", st("one_hot_encoding", ["city"])),
        ("log-neg", "negative", st("log_transform", ["a", "b"])),
        ("boxcox-neg", "negative", st("power_transformer", ["a"], method="box-cox")),
        ("scale-inf", "inf_huge", st("standard_scaler", ["inf", "huge", "big"])),
        ("minmax-const", "junk_columns", st("minmax_scaler", ["const"])),
        ("robust-const", "junk_columns", st("robust_scaler", ["const"])),
        ("corr-all", "collinear", st("correlation_removal", ["a", "b", "a0", "a1", "a2", "a3"])),
        ("drop-all", "ok", st("drop_columns", ["a", "b", "c"])),
        ("lowvar-all", "only_useless", st("low_variance_removal", ["const"])),
        ("fs-k", "ok", st("feature_selection", ["a", "b"], k=50)),
        ("dates-bad", "ok", st("date_extraction", ["c"])),
        ("missingcol", "ok", st("standard_scaler", ["nope"])),
        ("quantile-tiny", "rows12", st("quantile_transformer", ["a"], n_quantiles=1000)),
        ("winsor", "rows12", st("winsorization", ["a"])),
        ("outlier", "identical_rows", st("outlier_treatment", ["a"])),
        ("cast-int", "mixed", st("change_dtype", ["m"], dtype="int")),
        ("cast-float", "number_strings", st("change_dtype", ["price"], dtype="float")),
        ("cyclic", "ok", st("cyclical_encoding", ["a"], period=0)),
        ("impute-mean-text", "missing_lots", st("imputation", ["c"], strategy="mean")),
    ]
    for task in tasks:
        if task == "time_series":
            continue
        for tag, data, step in cases:
            for m in FAST[task][:2]:
                out.append(unit("steps", task, data, m, steps=[step], tag=tag))
    return out


def units_ensembles(tasks: tuple[str, ...]) -> list[dict[str, Any]]:
    out = []
    for task in tasks:
        if task not in SUPERVISED:
            continue
        groups = {
            "classification": [
                ("lr", "dt"), ("ridge", "svm"), ("lr", "svm"), ("dummy", "dt"), ("lr",),
                ("gpc", "qda", "nb"), ("catboost", "lightgbm", "xgboost"), ("mlp", "knn"),
            ],
            "regression": [
                ("lr", "dt"), ("huber", "ransac"), ("dummy", "lr"), ("lr",),
                ("catboost", "lightgbm", "xgboost"), ("mlp", "par"),
            ],
        }[task]  # fmt: skip
        datas = ("ok", "t_rare" if task == "classification" else "t_two_values", "rows12")
        specs = [
            {"kind": "blend", "method": "soft"}, {"kind": "blend", "method": "hard"},
            {"kind": "blend", "method": "nonsense"}, {"kind": "blend"}, {"kind": "stack"},
            {"kind": "stack", "meta_learner": "nope"}, {"kind": "stack", "meta_learner": "knn"},
        ]  # fmt: skip
        for members in groups:
            for data in datas:
                for i, e in enumerate(specs):
                    if data != "ok" and i in (2, 5):
                        continue
                    out.append(
                        unit(
                            "ensembles", task, data, "+".join(members), members=list(members),
                            ensemble=e, tag=f"e{i}",
                        )
                    )  # fmt: skip
    return out


GROUPS = {
    "data": units_data, "params": units_params, "pairs": units_pairs, "cv": units_cv,
    "tuning": units_tuning, "steps": units_steps, "ensembles": units_ensembles,
}  # fmt: skip


def build_units(groups: list[str], tasks: tuple[str, ...]) -> list[dict[str, Any]]:
    seen: dict[str, dict[str, Any]] = {}
    for g in groups:
        for u in GROUPS[g](tasks):
            seen.setdefault(u["id"], u)
    return list(seen.values())


# --------------------------------------------------------------- execution


class Runner:
    def __init__(self) -> None:
        import harness

        self.h = harness
        self.world = harness.World()
        self.world.set_explain(False)
        self.frames: dict[tuple[str, str], Any] = {}
        from pycaret_server.runs.orchestrator import RunOrchestrator

        runner = self

        def _load(_self: Any, spec: Any) -> tuple[Any, Any]:
            return runner.current.copy(), spec.target_override

        RunOrchestrator._load_raw_data = _load  # the CSV frame, with its inf values

    def frame(self, task: str, name: str) -> Any:
        key = (task, name)
        if key not in self.frames:
            self.frames[key] = mframes.build(task, name)
        return self.frames[key]

    # ------------------------------------------------------------- one unit

    def run(self, u: dict[str, Any]) -> dict[str, Any]:
        t0 = time.time()
        res = {**u, "outcome": "OK", "stage": "", "exc": "", "msg": "", "code": "", "frame": ""}
        try:
            res.update(self._run(u))
        except Exception as e:  # noqa: BLE001
            fr = self.h._frame_of(sys.exc_info(), self.h.ROOT)
            res.update(outcome="CRASH", stage="harness", exc=type(e).__name__, msg=str(e)[:300])
            res["frame"] = fr[0] or fr[1]
        res["secs"] = round(time.time() - t0, 2)
        return res

    def _fail(self, stage: str, e: BaseException) -> dict[str, Any]:
        from pycaret_server.errors import coded_params

        code, params = coded_params(e)
        fr = self.h._frame_of(sys.exc_info(), self.h.ROOT)
        return {
            "outcome": "HANDLED" if code else "CRASH", "stage": stage, "exc": type(e).__name__,
            "msg": str(getattr(e, "detail", None) or e)[:300], "code": code or "",
            "frame": fr[0] or fr[1], "params_out": params,
        }  # fmt: skip

    def _run(self, u: dict[str, Any]) -> dict[str, Any]:
        from pycaret_server.api import model_selection as ms
        from pycaret_server.api.cv_settings import validation_setup_params
        from pycaret_server.api.pipeline_specs import (
            check_spec_steps,
            check_steps_on_kinds,
            check_time_series_steps,
            check_validation_columns,
        )
        from pycaret_server.api.schemas import RunCreate
        from pycaret_server.db import Experiment, Job, PipelineSpec, Trial
        from pycaret_server.errors import ApiError
        from pycaret_server.runs import dispatch

        from pycaret.steps.dtypes import infer_kind

        task = u["task"]
        df = self.frame(task, u["data"])
        self.current = df
        target = "y" if task in SUPERVISED or task == "time_series" else None
        members = u.get("members") or [u["model"]]
        models = []
        for m in members:
            entry: dict[str, Any] = {"id": m}
            if u.get("params") and len(members) == 1:
                entry.update(mode="manual", params=dict(u["params"]))
            if u.get("tuning"):
                entry["tuning"] = dict(u["tuning"])
            models.append(entry)
        selection: dict[str, Any] = {"mode": "compare", "models": models}
        if u.get("validation"):
            selection["validation"] = dict(u["validation"])
        if task == "time_series":
            selection["forecast"] = dict(u.get("forecast") or {"fh": 6, "fold": 2})
        steps = u.get("steps") or []
        setup_over: dict[str, Any] = {}
        # ---- the gate of create + execute
        try:
            ms.validate_model_selection(task, selection)
            check_spec_steps(steps)
            check_validation_columns(
                task, selection, target=target, steps=steps, columns=list(df.columns)
            )
            kinds = {str(c): infer_kind(df[c]) for c in df.columns}
            if steps:
                check_steps_on_kinds(steps, list(kinds), kinds, task=task, target=target)
            setup_over = {
                **ms.forecast_setup_params(task, selection),
                **validation_setup_params(task, selection),
            }
            if task == "time_series":
                from pycaret_server.runs.time_series import prepare_time_series_frame

                check_time_series_steps(steps, target, date_column=None)
                prepared = prepare_time_series_frame(
                    df, target, date_column=setup_over.get(ms.DATE_COLUMN_SETUP_KEY), steps=steps
                )
                setup_over[ms.TIME_INDEX_SETUP_KEY] = prepared.attrs.get("time_index")
                need = ms.min_rows_for_forecast(setup_over)
                if len(prepared) < need:
                    raise ApiError(422, "a_forecast_horizon_of_setup_with_setup2", f"needs {need}")
            self._preflight(task, df, target, selection, setup_over, steps)
            plan, model_id, plan_params = ms.run_plan_from_selection(selection)
        except Exception as e:  # noqa: BLE001
            return self._fail("gate", e)

        base: dict[str, Any] = {"n_jobs": 1, "session_id": 7}
        if task in SUPERVISED and u.get("fold", 3) is not None:
            base["fold"] = u.get("fold", 3)
        with self.world.sess_mod.session_factory() as db:
            exp = Experiment(
                project_id=self.world.project_id, name=f"e-{time.time_ns()}", task=task,
                target=target, setup_params=base, created_by="bb-user",
            )  # fmt: skip
            db.add(exp)
            db.flush()
            spec = PipelineSpec(
                experiment_id=exp.id, name=f"s-{time.time_ns()}", family_id=str(time.time_ns()),
                version=1, steps_json=steps, model_selection_json=selection, created_by="bb-user",
            )  # fmt: skip
            db.add(spec)
            db.commit()
            jobs: list[str] = []
            real = dispatch._enqueue_or_submit
            dispatch._enqueue_or_submit = lambda js, settings: jobs.extend(j.id for j in js)
            try:
                run = dispatch.dispatch_run(
                    db, exp,
                    RunCreate(plan=plan, model_id=model_id, plan_params=plan_params,
                              data_inline=[{"x": 1}]),
                    user_id="bb-user", pipeline_spec=spec, setup_overrides=setup_over or None,
                )  # fmt: skip
            except Exception as e:  # noqa: BLE001
                return self._fail("dispatch", e)
            finally:
                dispatch._enqueue_or_submit = real
            run_id = run.id
            base_ids = {
                t.id for t in db.query(Trial).filter(Trial.run_id == run_id) if t.is_baseline
            }
            jobs = [
                j for j in jobs if (db.get(Job, j).payload or {}).get("trial_id") not in base_ids
            ]
        self.world.captured.clear()
        for jid in jobs:
            self.world.orch_mod.execute_trial_job(jid)
        with self.world.sess_mod.session_factory() as db:
            trials = [
                t for t in db.query(Trial).filter(Trial.run_id == run_id) if t.id not in base_ids
            ]
        for t in trials:
            bad = self._judge_trial(u, df, t)
            if bad:
                return bad
        if u.get("ensemble"):
            return self._ensemble(u, df, run_id, trials)
        return {}

    def _preflight(self, *args: Any) -> None:
        """The run-level preflight of this branch, when it exists."""
        try:
            from pycaret_server.runs.run_preflight import refuse_blocking
        except ImportError:
            return
        task, df, target, selection, setup, steps = args
        refuse_blocking(
            df, task=task, target=target, selection=selection, setup_params=setup, steps=steps
        )

    # ------------------------------------------------------------- judging

    def _judge_trial(self, u: dict[str, Any], df: Any, t: Any) -> dict[str, Any] | None:
        params = t.params or {}
        notes = [n.get("code", "") for n in params.get("_notes") or []]
        if t.status != "succeeded":
            exc, msg = self.h.split_error(t.error)
            err = params.get("_error")
            rec = next((r for r in self.world.captured if r.exc_info), None)
            fr = self.h._frame_of(rec.exc_info, self.h.ROOT) if rec else ("", "")
            code = err.get("code") if isinstance(err, dict) else ""
            return {
                "outcome": "HANDLED" if code else "CRASH", "stage": "trial", "exc": exc,
                "msg": (msg or str(t.error))[:300], "code": code or "", "frame": fr[0] or fr[1],
                "inner": fr[1],
            }  # fmt: skip
        return self._sanity(u, df, t, notes)

    def _wrong(self, what: str, msg: str, notes: list[str]) -> dict[str, Any]:
        return {"outcome": "WRONG", "stage": what, "msg": msg[:300], "notes": notes}

    def _sanity(self, u: dict[str, Any], df: Any, t: Any, notes: list[str]) -> dict | None:  # noqa: C901
        import numpy as np
        import pandas as pd

        task, model = u["task"], t.model_id
        flagged = [n for n in notes if n.startswith(("result_", "trial_", "cv_", "data_"))]
        m = t.metrics or {}
        nums = {
            k: float(v)
            for k, v in m.items()
            if isinstance(v, (int, float)) and not isinstance(v, bool)
        }
        bad = [k for k, v in nums.items() if not math.isfinite(v)]
        if bad and not flagged:
            return self._wrong("metrics", f"non-finite {bad}", notes)
        if task in (*SUPERVISED, "time_series") and not nums and not flagged:
            return self._wrong("metrics", "no metrics", notes)
        pipe = self.h._load_pipe(t.stored_path)
        if task == "time_series":
            fh = int((u.get("forecast") or {}).get("fh", 6))
            if any(c in df.columns for c in ("promo", "temp", "k")):
                return None
            try:
                y = np.asarray(pipe.predict(fh=list(range(1, fh + 1))), dtype=float).ravel()
            except Exception as e:  # noqa: BLE001
                return self._fail("forecast", e)
            if not np.isfinite(y).all() and not flagged:
                return self._wrong("forecast", "non-finite forecast", notes)
            hist = pd.to_numeric(df["y"], errors="coerce").replace([np.inf, -np.inf], np.nan)
            span = float(hist.max() - hist.min()) or 1.0
            if np.nanmax(np.abs(y - float(hist.mean()))) > 50 * span and not flagged:
                return self._wrong("forecast", f"forecast {np.nanmax(np.abs(y)):.3g}", notes)
            zero = [k for k in ("MASE", "RMSSE", "MAE", "RMSE") if nums.get(k) == 0.0]
            if zero and float(hist.std() or 0) > 0 and not flagged:
                return self._wrong("metrics", f"error exactly 0 on {zero}", notes)
            if any(abs(v) > 1e6 for k, v in nums.items() if k in ("MAPE", "SMAPE", "MASE")):
                if not flagged:
                    return self._wrong("metrics", f"absurd {nums}", notes)
            return None
        X = df.drop(columns=["y"], errors="ignore")
        try:
            from pycaret_server.serving import conform_input, predict_typed

            y = np.asarray(predict_typed(pipe, conform_input(pipe, X)))
        except Exception as e:  # noqa: BLE001
            return self._fail("predict", e)
        s = pd.Series(list(y))
        if s.isna().any() and not flagged:
            return self._wrong("predict", f"{int(s.isna().sum())} NaN predictions", notes)
        if flagged or model == "dummy":
            return None
        if task == "clustering":
            labels = set(int(v) for v in s)
            real = labels - {-1}
            noise = float((s == -1).mean())
            if len(real) <= 1:
                return self._wrong("clusters", f"{len(real)} cluster(s), noise {noise:.0%}", notes)
            if len(real) >= 0.8 * len(s):
                return self._wrong("clusters", f"{len(real)} clusters for {len(s)} rows", notes)
            if noise > 0.8:
                return self._wrong("clusters", f"noise {noise:.0%}", notes)
            if s.value_counts(normalize=True).iloc[0] > 0.97:
                return self._wrong("clusters", "one cluster holds >97% of rows", notes)
            return None
        if task == "anomaly":
            rate = float((s == 1).mean())
            if rate == 0 or rate > 0.5:
                return self._wrong("anomalies", f"{rate:.0%} of rows flagged", notes)
            return None
        if len(s) > 5 and s.nunique() == 1:
            return self._wrong("predict", "constant predictions", notes)
        acc, r2 = nums.get("Accuracy"), nums.get("R2")
        if acc == 1.0 or (r2 is not None and r2 >= 0.99999):
            return self._wrong("metrics", f"perfect score {acc or r2}", notes)
        if r2 is not None and r2 < -1:
            return self._wrong("metrics", f"R2 {r2:.4g}", notes)
        if acc is not None:
            share = float(df["y"].value_counts(normalize=True).iloc[0])
            if acc <= share - 0.15 or (share > 0.85 and acc <= share):
                return self._wrong("metrics", f"accuracy {acc:.2f} <= majority {share:.2f}", notes)
        if any(abs(v) > 1e6 for k, v in nums.items() if k in ("MAPE", "RMSLE")):
            return self._wrong("metrics", f"absurd {nums}", notes)
        if len(df) < 20:
            return self._wrong("size", f"{len(df)} rows and no warning", notes)
        return None

    def _ensemble(self, u: dict, df: Any, run_id: str, trials: list) -> dict[str, Any]:
        from pycaret_server.db import Run, Trial
        from pycaret_server.errors import coded_params
        from pycaret_server.runs import ensembles as ens

        e = u["ensemble"]
        try:
            with self.world.sess_mod.session_factory() as db:
                run = db.get(Run, run_id)
                members = [db.get(Trial, t.id) for t in trials]
                resolved = ens.resolve_ensemble(
                    run=run, trials_by_id={m.id: m for m in members}, kind=e["kind"],
                    trial_ids=[m.id for m in members], method=e.get("method"),
                    meta_learner=e.get("meta_learner"),
                    proba_ids=ens.soft_voting_model_ids(u["task"]),
                )  # fmt: skip
                override = ens.member_setup_override(db, members)
                captured: list[str] = []
                self.world.orch_mod.get_orchestrator().submit_job = lambda jid, fn: captured.append(
                    jid
                )
                tid = ens.create_ensemble_trial(db, run, resolved, members, override).id
        except Exception as exc:  # noqa: BLE001
            out = self._fail("ensemble-setup", exc)
            if not out["code"] and getattr(exc, "reason_code", None):
                out.update(outcome="HANDLED", code=exc.reason_code)
            return out
        self.world.captured.clear()
        for jid in captured:
            ens.execute_ensemble_job(jid)
        with self.world.sess_mod.session_factory() as db:
            t = db.get(Trial, tid)
        coded_params(Exception())
        return self._judge_trial(u, df, t) or {}


# -------------------------------------------------------------- supervisor


def _read(out: Path) -> list[dict[str, Any]]:
    if not out.exists():
        return []
    rows = []
    for line in out.read_text(encoding="utf-8").splitlines():
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError:
            pass
    return rows


def worker(ids_file: Path, out: Path) -> None:
    units = json.loads(ids_file.read_text(encoding="utf-8"))
    r = Runner()
    for u in units:
        res = r.run(u)
        with out.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(res, default=str) + "\n")
    os._exit(0)


def kill_tree(proc: subprocess.Popen) -> None:
    """Stop the worker this process started (and the interpreter behind its launcher)."""
    if os.name == "nt":
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)], capture_output=True)
    else:
        proc.kill()


def supervise(units: list[dict[str, Any]], out: Path, timeout: float, chunk: int) -> None:
    done = {r["id"] for r in _read(out)}
    todo = [u for u in units if u["id"] not in done]
    print(f"{len(todo)} units to run ({len(done)} done)", flush=True)
    while todo:
        batch = todo[:chunk]
        idf = out.with_suffix(".units.json")
        idf.write_text(json.dumps(batch), encoding="utf-8")
        proc = subprocess.Popen(
            [sys.executable, str(Path(__file__)), "--worker", str(idf), "--out", str(out)],
            stdout=subprocess.DEVNULL, stderr=open(out.with_suffix(".stderr.log"), "ab"),
        )  # fmt: skip
        size, last, first = -1, time.time(), True
        while proc.poll() is None:
            time.sleep(0.5)
            now = out.stat().st_size if out.exists() else 0
            if now != size:
                first = size == -1
                size, last = now, time.time()
            if time.time() - last > timeout + (60 if first else 0):
                kill_tree(proc)
                break
        proc.wait()
        done = {r["id"] for r in _read(out)}
        left = [u for u in todo if u["id"] not in done]
        stuck = next((u for u in batch if u["id"] not in done), None)
        if stuck is not None:
            rec = {**stuck, "outcome": "HANG", "stage": "timeout", "exc": "", "code": "",
                   "msg": f"no result after {timeout}s (exit {proc.returncode})", "frame": "",
                   "secs": timeout}  # fmt: skip
            with out.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(rec) + "\n")
            left = [u for u in left if u["id"] != stuck["id"]]
            print(f"  HANG {stuck['id']}", flush=True)
        todo = left
        print(f"  {len(todo)} left", flush=True)


def summary(rows: list[dict[str, Any]], detail: str | None) -> None:
    rows = list({r["id"]: r for r in rows}.values())
    tot = collections.Counter(r["outcome"] for r in rows)
    print(f"units={len(rows)} " + " ".join(f"{k}={v}" for k, v in sorted(tot.items())))
    by: dict[str, collections.Counter] = collections.defaultdict(collections.Counter)
    for r in rows:
        by[f"{r['group']}/{r['task']}"][r["outcome"]] += 1
    for g, c in sorted(by.items()):
        print(f"  {g:28s} " + " ".join(f"{k}={v}" for k, v in sorted(c.items())))
    if detail:
        sig: dict[tuple, list] = collections.defaultdict(list)
        for r in rows:
            if r["outcome"] == detail:
                msg = "".join("#" if ch.isdigit() else ch for ch in r["msg"])[:110]
                sig[(r["task"][:4], r["stage"], r["exc"], msg)].append(r)
        for k, v in sorted(sig.items(), key=lambda kv: -len(kv[1]))[:80]:
            datas = collections.Counter(x["data"] for x in v).most_common(6)
            mods = collections.Counter(x["model"] for x in v).most_common(8)
            print(
                f"{len(v):4d} {k}\n       data={dict(datas)} models={dict(mods)} e.g. {v[0]['id']}"
            )


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--groups", default="data")
    ap.add_argument("--tasks", default=",".join(TASKS))
    ap.add_argument("--only")
    ap.add_argument("--out", default="misconfig.jsonl")
    ap.add_argument("--timeout", type=float, default=45)
    ap.add_argument("--chunk", type=int, default=250)
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--summary")
    ap.add_argument("--detail")
    ap.add_argument("--worker")
    a = ap.parse_args()
    if a.summary:
        return summary(_read(Path(a.summary)), a.detail)
    if a.worker:
        return worker(Path(a.worker), Path(a.out))
    sys.path.insert(0, str(HERE.parents[3] / "packages" / "engine"))
    sys.path.insert(0, str(HERE.parents[1]))
    units = build_units(a.groups.split(","), tuple(a.tasks.split(",")))
    if a.only:
        units = [u for u in units if a.only in u["id"]]
    if a.list:
        print(collections.Counter((u["group"], u["task"]) for u in units), len(units))
        return None
    out = Path(a.out).resolve()
    supervise(units, out, a.timeout, a.chunk)
    return summary(_read(out), None)


if __name__ == "__main__":
    main()
