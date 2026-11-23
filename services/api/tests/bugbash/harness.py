"""Drive one Studio combination through the production trial path.

What is real (imported, not re-implemented):
  * the spec gate of ``create_pipeline_spec`` / ``execute_pipeline_spec``
    (``validate_model_selection``, ``check_validation_columns``,
    ``check_time_series_steps``, forecast/validation setup params,
    ``run_plan_from_selection``),
  * ``dispatch_run`` (Run + Trial + Job rows, baseline trial),
  * ``execute_trial_job`` (``_fit_experiment_from_payload``, ``execute_plan``,
    ``tune_model``, artifact save, metrics summary, explainability),
  * ``resolve_ensemble`` / ``create_ensemble_trial`` / ``execute_ensemble_job``,
  * artifact load + ``pipe.predict(df)`` exactly as ``serving.predict_frame``.

What is emulated: HTTP (no TestClient), the in-process executor (jobs are
captured and run synchronously), the dataset (``data_inline`` rows built from
a CSV round trip), and the UI ``/validate`` call (``simulate_schema`` with the
dtype kinds a UI would derive).

Outcome vocabulary: OK / HANDLED / CRASH / WRONG / HANG (HANG is set by the driver).
"""

from __future__ import annotations

import json
import logging
import math
import os
import re
import sys
import tempfile
import time
import traceback
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]  # repo / worktree root
for p in (ROOT / "packages" / "engine", ROOT / "services" / "api", HERE):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

import frames  # noqa: E402

#: Exception types that carry a plain-English, user-directed message by design.
CLEAN_TYPES = {
    "StepValidationError", "TimeSeriesDataError", "ConfigurationError", "UnknownModelError",
    "UnknownMetricError", "MissingStepExtraError", "HTTPException", "EnsembleRequestError",
    "PlanLimitExceeded", "PredictSchemaError",
}  # fmt: skip


def _clean(exc: BaseException) -> bool:
    return bool(getattr(exc, "code", None)) or type(exc).__name__ in CLEAN_TYPES


@dataclass
class Combo:
    id: str
    group: str
    task: str
    profile: dict[str, Any]
    steps: list[dict[str, Any]] = field(default_factory=list)
    models: list[dict[str, Any]] = field(default_factory=lambda: [{"id": "lr"}])
    validation: dict[str, Any] | None = None
    forecast: dict[str, Any] | None = None
    ensemble: dict[str, Any] | None = None  # {"kind","method","meta_learner"}
    finalize: bool = False
    predict: bool = True
    explain: bool = False
    note: str = ""
    action: str | None = None  # tune | Bagging | Boosting

    def to_json(self) -> dict[str, Any]:
        return self.__dict__.copy()


# ---------------------------------------------------------------- world


class World:
    """One sqlite DB + artifact dir shared by every combo of a worker process."""

    def __init__(self) -> None:
        self.dir = Path(tempfile.mkdtemp(prefix="bugbash_"))
        os.environ["PYCARET_DATABASE_URL"] = f"sqlite:///{self.dir / 'bb.db'}"
        os.environ["PYCARET_JWT_SECRET"] = "bugbash-secret"
        os.environ["PYCARET_ARTIFACT_DIR"] = str(self.dir / "artifacts")
        os.environ["PYCARET_RUNS_BACKEND"] = "inprocess"
        from sqlalchemy import create_engine
        from sqlalchemy.orm import sessionmaker

        from pycaret_server.config import get_settings

        get_settings.cache_clear()
        from pycaret_server.db import Base
        from pycaret_server.db import session as sess_mod

        sess_mod.engine = create_engine(
            os.environ["PYCARET_DATABASE_URL"],
            connect_args={"check_same_thread": False},
            future=True,
        )
        sess_mod.session_factory = sessionmaker(
            bind=sess_mod.engine, autocommit=False, autoflush=False, expire_on_commit=False
        )
        Base.metadata.create_all(sess_mod.engine)
        self.sess_mod = sess_mod
        from pycaret_server.db import Project, Workspace

        with sess_mod.session_factory() as db:
            ws = Workspace(name="bb", created_by="bb-user")
            db.add(ws)
            db.flush()
            pr = Project(workspace_id=ws.id, name="bb", created_by="bb-user")
            db.add(pr)
            db.commit()
            self.workspace_id, self.project_id = ws.id, pr.id
        from pycaret_server.runs import orchestrator

        self.orch_mod = orchestrator
        self._stub_explain = True
        self._real_explain = orchestrator._safe_explain
        self.captured: list[logging.LogRecord] = []
        self.notes: list[str] = []

        class _H(logging.Handler):
            def emit(h, rec: logging.LogRecord) -> None:  # noqa: N805
                if rec.exc_info:
                    self.captured.append(rec)

        logging.getLogger("pycaret_server").addHandler(_H())
        logging.getLogger("pycaret_server").setLevel(logging.ERROR)

    def set_explain(self, on: bool) -> None:
        self.orch_mod._safe_explain = (
            self._real_explain if on else (lambda *a, **k: {"status": "skipped", "reason": "bb"})
        )


# ---------------------------------------------------------------- helpers


def split_error(err: str | None) -> tuple[str, str]:
    if not err:
        return "", ""
    head, _, rest = err.partition(": ")
    if head.isidentifier() or head.replace(".", "").isidentifier():
        return head.split(".")[-1], rest
    return "", err


def _frame_of(exc_info: Any, root: Path) -> tuple[str, str]:
    """(repo frame, innermost frame) of an exception, as ``file:func:line``."""
    tb = traceback.extract_tb(exc_info[2])
    if not tb:
        return "", ""

    def fmt(f: Any) -> str:
        fn = f.filename.replace("\\", "/")
        for key in ("packages/engine/", "services/api/", "site-packages/"):
            if key in fn:
                fn = fn.split(key, 1)[1]
                break
        return f"{fn}:{f.name}:{f.lineno}"

    mine = [f for f in tb if str(root).replace("\\", "/") in f.filename.replace("\\", "/")]
    return (fmt(mine[-1]) if mine else ""), fmt(tb[-1])


def ui_kinds(df: pd.DataFrame) -> dict[str, str]:
    """Best-case dtype kinds a UI would send to ``POST /pipeline-specs/{id}/validate``."""
    out: dict[str, str] = {}
    for c in df.columns:
        s = df[c]
        if pd.api.types.is_bool_dtype(s):
            out[c] = "boolean"
        elif pd.api.types.is_numeric_dtype(s):
            out[c] = "numeric"
        else:
            nn = s.dropna().astype(str)
            if len(nn) and pd.to_datetime(nn, errors="coerce", format="mixed").notna().mean() > 0.9:
                out[c] = "datetime"
            elif len(nn) and nn.str.split().str.len().mean() >= 3:
                out[c] = "text"
            else:
                out[c] = "categorical"
    return out


def _finite_issue(metrics: dict[str, Any] | None) -> str | None:
    if not metrics:
        return "empty metrics"
    bad = []
    for k, v in metrics.items():
        if isinstance(v, (int, float)) and not isinstance(v, bool) and not math.isfinite(v):
            bad.append(k)
    return f"non-finite metrics: {bad}" if bad else None


# ---------------------------------------------------------------- the run


def run_combo(world: World, c: Combo) -> dict[str, Any]:
    t0 = time.time()
    res: dict[str, Any] = {
        "id": c.id, "group": c.group, "task": c.task, "outcome": "OK", "stage": "",
        "exc_type": "", "message": "", "frame": "", "inner_frame": "", "has_code": False,
        "ui_validate": "", "notes": [], "combo": c.to_json(),
    }  # fmt: skip

    def finish(outcome: str, stage: str, exc: str = "", msg: str = "", frame=("", "")) -> dict:
        res.update(
            outcome=outcome, stage=stage, exc_type=exc, message=msg[:400],
            frame=frame[0], inner_frame=frame[1], secs=round(time.time() - t0, 2),
        )  # fmt: skip
        return res

    try:
        return _run(world, c, res, finish)
    except BaseException as e:  # noqa: BLE001
        if isinstance(e, KeyboardInterrupt):
            raise
        return finish("CRASH", "harness", type(e).__name__, str(e), _frame_of(sys.exc_info(), ROOT))


def _run(world: World, c: Combo, res: dict, finish) -> dict[str, Any]:
    from fastapi import HTTPException

    from pycaret.steps.compiler import StepValidationError, simulate_schema
    from pycaret_server.api import model_selection as ms
    from pycaret_server.api.cv_settings import validation_setup_params
    from pycaret_server.api.pipeline_specs import check_time_series_steps, check_validation_columns
    from pycaret_server.db import Experiment, Job, PipelineSpec, Trial
    from pycaret_server.runs import dispatch

    world.set_explain(c.explain)
    world.notes = res["notes"]
    df = frames.build_frame(c.profile)
    target = c.profile.get("target_name", "y") if c.profile.get("target") else None
    if c.profile.get("target") == "ts":
        target = "y"
    task = c.task
    selection: dict[str, Any] = {"mode": "compare", "models": c.models}
    if c.validation:
        selection["validation"] = c.validation
    if c.forecast is not None:
        selection["forecast"] = c.forecast

    # ---- UI validate (informational)
    try:
        simulate_schema(c.steps, list(df.columns), column_dtypes=ui_kinds(df))
        res["ui_validate"] = "valid"
    except StepValidationError as e:
        res["ui_validate"] = f"invalid: {e.message[:120]}"
    except Exception as e:  # noqa: BLE001
        res["ui_validate"] = f"VALIDATOR CRASH {type(e).__name__}: {str(e)[:120]}"

    # ---- spec gate (create + execute)
    setup_over: dict[str, Any] = {}
    try:
        ms.validate_model_selection(task, selection)
        check_validation_columns(
            task, selection, target=target, steps=c.steps, columns=list(df.columns)
        )
        setup_over = {
            **ms.forecast_setup_params(task, selection),
            **validation_setup_params(task, selection),
        }
        if task == "time_series":
            from pycaret_server.runs.time_series import (
                date_column_from_schema,
                prepare_time_series_frame,
            )

            schema = {
                "columns": [{"name": k, "dtype": str(v)} for k, v in df.dtypes.items()],
                "sample_rows": json.loads(df.head(5).to_json(orient="records")),
            }
            check_time_series_steps(
                c.steps, target,
                date_column=(c.forecast or {}).get("date_column")
                or date_column_from_schema(schema, target),
            )  # fmt: skip
            prepared = prepare_time_series_frame(
                df, target, date_column=setup_over.get(ms.DATE_COLUMN_SETUP_KEY), steps=c.steps
            )
            setup_over[ms.TIME_INDEX_SETUP_KEY] = prepared.attrs.get("time_index")
            need = ms.min_rows_for_forecast(setup_over)
            if len(prepared) < need:
                raise HTTPException(422, f"needs at least {need} rows; has {len(prepared)}")
        plan, model_id, plan_params = ms.run_plan_from_selection(selection)
    except HTTPException as e:
        return finish("HANDLED", "gate", "HTTPException", f"{e.status_code} {e.detail}")
    except StepValidationError as e:
        return finish("HANDLED", "gate", "StepValidationError", e.message)
    except Exception as e:  # noqa: BLE001
        if type(e).__name__ == "TimeSeriesDataError":  # the API turns it into a 422
            return finish("HANDLED", "gate", "TimeSeriesDataError", str(e))
        return finish("CRASH", "gate", type(e).__name__, str(e), _frame_of(sys.exc_info(), ROOT))

    # ---- dispatch
    base_setup: dict[str, Any] = {"n_jobs": 1, "session_id": 7}
    if task in ("classification", "regression"):
        base_setup["fold"] = 3
    rows = json.loads(df.to_json(orient="records"))
    from pycaret_server.api.schemas import RunCreate

    with world.sess_mod.session_factory() as db:
        exp = Experiment(
            project_id=world.project_id, name=f"e-{c.id}"[:120], task=task, target=target,
            setup_params=base_setup, created_by="bb-user",
        )  # fmt: skip
        db.add(exp)
        db.flush()
        spec = PipelineSpec(
            experiment_id=exp.id, name=f"s-{c.id}"[:120], family_id=c.id[:36], version=1,
            steps_json=c.steps, model_selection_json=selection, created_by="bb-user",
        )  # fmt: skip
        db.add(spec)
        db.commit()
        captured: list[str] = []
        real = dispatch._enqueue_or_submit
        dispatch._enqueue_or_submit = lambda jobs, settings: captured.extend(j.id for j in jobs)
        try:
            run = dispatch_run_safe(
                db, exp, RunCreate(plan=plan, model_id=model_id, plan_params=plan_params,
                                   data_inline=rows), spec, setup_over,
            )  # fmt: skip
        except HTTPException as e:
            return finish("HANDLED", "dispatch", "HTTPException", f"{e.status_code} {e.detail}")
        except Exception as e:  # noqa: BLE001
            return finish("CRASH", "dispatch", type(e).__name__, str(e),
                          _frame_of(sys.exc_info(), ROOT))  # fmt: skip
        finally:
            dispatch._enqueue_or_submit = real
        run_id = run.id

    # ---- execute trial jobs synchronously
    world.captured.clear()
    for jid in captured:
        world.orch_mod.execute_trial_job(jid)
    with world.sess_mod.session_factory() as db:
        trials = list(db.query(Trial).filter(Trial.run_id == run_id).all())
    failed = [t for t in trials if t.status != "succeeded"]
    if failed:
        t = failed[0]
        exc, msg = split_error(t.error)
        rec = next((r for r in world.captured if r.exc_info), None)
        fr = _frame_of(rec.exc_info, ROOT) if rec else ("", "")
        label = "baseline" if t.is_baseline else t.model_id
        res["notes"].append(f"failed trial: {label}; {len(failed)} failed of {len(trials)}")
        coded = isinstance((t.params or {}).get("_error"), dict)
        res["has_code"] = coded
        kind = "HANDLED" if exc in CLEAN_TYPES or coded else "CRASH"
        return finish(kind, f"trial:{label}", exc or "?", msg or (t.error or t.status), fr)
    prim = [t for t in trials if not t.is_baseline]
    for t in trials:
        issue = _finite_issue(t.metrics) if task in ("classification", "regression") else None
        if issue:
            return finish("WRONG", f"metrics:{'baseline' if t.is_baseline else t.model_id}",
                          "", issue)  # fmt: skip
        if (t.params or {}).get("_tuning_skipped"):
            res["notes"].append(f"tuning skipped: {t.params['_tuning_skipped']}")
    for t in prim:
        ex = t.explain or {}
        if ex.get("status") == "failed":
            res["notes"].append(f"explain failed: {str(ex.get('error'))[:150]}")
            res["outcome_hint"] = "explain-failed"

    # ---- ensemble
    if c.ensemble:
        r = _ensemble(world, c, run_id, prim)
        if r:
            return finish(*r)

    # ---- predict on new rows
    if c.predict and task != "time_series":
        for t in prim:
            r = _predict(world, c, df, t.stored_path, f"trial:{t.model_id}")
            if r:
                return finish(*r)
    # ---- tune / bag / boost, as the results screen does
    if c.action and prim:
        r = _action(world, c, df, run_id, prim[0])
        if r:
            return finish(*r)
    # ---- finalize + predict
    if c.finalize and task in ("classification", "regression"):
        with world.sess_mod.session_factory() as db:
            job = db.query(Job).filter(Job.run_id == run_id, Job.kind == "trial").first()
            payload = dict(job.payload)
        r = _finalize(world, c, df, payload, run_id)
        if r:
            return finish(*r)
    if res.get("outcome_hint"):
        res["outcome"] = "OK"
    return finish("OK", "done")


def dispatch_run_safe(db, exp, payload, spec, setup_over):
    from pycaret_server.runs import dispatch

    return dispatch.dispatch_run(
        db, exp, payload, user_id="bb-user", pipeline_spec=spec, setup_overrides=setup_over or None
    )


def _load_pipe(uri: str):
    import cloudpickle

    from pycaret_server.storage import get_object_store

    return cloudpickle.loads(get_object_store().get_bytes(uri))


def _check_preds(pipe, X: pd.DataFrame, stage: str, task: str, labels: set | None = None):
    from pycaret_server.serving import conform_input, predict_typed

    X = conform_input(pipe, X)
    y = predict_typed(pipe, X)
    if len(y) != len(X):
        return ("WRONG", stage, "", f"{len(y)} predictions for {len(X)} rows")
    arr = pd.Series(list(y))
    if arr.isna().any():
        return ("WRONG", stage, "", f"NaN predictions: {int(arr.isna().sum())}/{len(arr)}")
    if task == "classification" and labels is not None and not set(map(str, y)) <= labels:
        return ("WRONG", stage, "", f"predicted {sorted(set(map(str, y)))}, trained on {sorted(labels)}")
    if task == "classification" and hasattr(pipe, "predict_proba"):
        try:
            pr = np.asarray(pipe.predict_proba(X), dtype=float)
        except Exception:  # noqa: BLE001 - serving swallows this too
            return None
        if not np.isfinite(pr).all():
            return ("WRONG", stage, "", "non-finite predict_proba")
    return None


def _predict(world: World, c: Combo, train: pd.DataFrame, uri: str, label: str):
    try:
        pipe = _load_pipe(uri)
    except Exception as e:  # noqa: BLE001
        return ("CRASH", f"load:{label}", type(e).__name__, str(e), _frame_of(sys.exc_info(), ROOT))
    return _probe(world, c, train, pipe, f"predict:%s:{label}")


def _probe(world: World, c: Combo, train: pd.DataFrame, pipe, stage_fmt: str):
    """Run fresh / unseen-category / NaN probes; return the first failure and
    note the others (so one root cause does not hide another)."""
    fails = []
    tgt = c.profile.get("target_name", "y")
    labels = None
    if c.task == "classification" and tgt in train and "finalize" not in stage_fmt:
        labels = set(map(str, train[tgt].dropna().unique()))
        # A target with gaps is read as float; "1.0" and "1" are the same class.
        labels |= {str(int(float(v))) for v in labels if re.fullmatch(r"-?\d+\.0", v)}
    for mode in ("fresh", "unseen", "nan", "missing", "extra", "reordered", "mistyped", "onerow"):
        stage = stage_fmt % mode
        X = frames.predict_rows(c.profile, train, mode=mode)
        try:
            bad = _check_preds(pipe, X, stage, c.task, labels)
        except Exception as e:  # noqa: BLE001
            kind = "HANDLED" if _clean(e) else "CRASH"
            bad = (kind, stage, type(e).__name__, str(e), _frame_of(sys.exc_info(), ROOT))
            if kind == "HANDLED" and mode in ("missing", "mistyped", "unseen"):
                bad = None  # a coded refusal is the right answer here
        if bad:
            fails.append(bad)
    for extra in fails[1:]:
        world.notes.append(f"also {extra[0]} at {extra[1]}: {extra[2]}: {str(extra[3])[:100]}")
    return fails[0] if fails else None


def _action(world: World, c: Combo, train: pd.DataFrame, run_id: str, trial: Any):
    from types import SimpleNamespace

    from pycaret.core.label_pipeline import with_original_labels, without_labels

    from pycaret_server.db import Job
    from pycaret_server.runs.orchestrator import _fit_experiment_from_payload

    stage = f"action:{c.action}"
    try:
        with world.sess_mod.session_factory() as db:
            job = db.query(Job).filter(Job.run_id == run_id, Job.kind == "trial").first()
            payload = dict(job.payload)
        run = SimpleNamespace(id=run_id, experiment_id=payload["experiment_id"], snapshot={})
        exp, _spec = _fit_experiment_from_payload(payload, run)
        pipe = without_labels(_load_pipe(trial.stored_path))
        if c.action == "tune":
            out = exp.tune_model(pipe, n_iter=2)
        else:
            out = exp.ensemble_model(pipe, method=c.action, n_estimators=3)
        return _probe(world, c, train, with_original_labels(out.pipeline, exp), stage + ":%s")
    except Exception as e:  # noqa: BLE001
        kind = "HANDLED" if _clean(e) else "CRASH"
        return (kind, stage, type(e).__name__, str(e), _frame_of(sys.exc_info(), ROOT))


def _finalize(world: World, c: Combo, train: pd.DataFrame, payload: dict, run_id: str):
    from types import SimpleNamespace

    from pycaret_server.runs.orchestrator import _fit_experiment_from_payload

    stage = "finalize"
    try:
        run = SimpleNamespace(id=run_id, experiment_id=payload["experiment_id"], snapshot={})
        exp, spec = _fit_experiment_from_payload(payload, run)
        model = exp.create_model(str(payload["model_id"]), **(payload.get("plan_params") or {}))
        fin = exp.finalize_model(model.pipeline)
        pipe = fin.pipeline
        bad = _probe(world, c, train, pipe, "finalize-predict:%s")
        if bad:
            return bad
    except Exception as e:  # noqa: BLE001
        kind = "HANDLED" if _clean(e) else "CRASH"
        return (kind, stage, type(e).__name__, str(e), _frame_of(sys.exc_info(), ROOT))
    return None


def _ensemble(world: World, c: Combo, run_id: str, prim: list):
    from pycaret_server.db import Job, Run, Trial
    from pycaret_server.runs import ensembles as ens

    spec = c.ensemble or {}
    try:
        with world.sess_mod.session_factory() as db:
            run = db.get(Run, run_id)
            members = [db.get(Trial, t.id) for t in prim]
            by_id = {m.id: m for m in members}
            proba = ens.soft_voting_model_ids(c.task)
            resolved = ens.resolve_ensemble(
                run=run, trials_by_id=by_id, kind=spec["kind"], trial_ids=[m.id for m in members],
                method=spec.get("method"), meta_learner=spec.get("meta_learner"), proba_ids=proba,
            )  # fmt: skip
            override = ens.member_setup_override(db, members)
            captured: list[str] = []
            orch = world.orch_mod.get_orchestrator()
            orch.submit_job = lambda jid, fn: captured.append(jid)
            trial = ens.create_ensemble_trial(db, run, resolved, members, override)
            tid = trial.id
        world.captured.clear()
        for jid in captured:
            ens.execute_ensemble_job(jid)
        with world.sess_mod.session_factory() as db:
            t = db.get(Trial, tid)
            if t.status != "succeeded":
                exc, msg = split_error(t.error)
                rec = next((r for r in world.captured if r.exc_info), None)
                fr = _frame_of(rec.exc_info, ROOT) if rec else ("", "")
                kind = "HANDLED" if exc in CLEAN_TYPES else "CRASH"
                return (kind, f"ensemble:{spec['kind']}", exc or "?", msg or str(t.error), fr)
            issue = _finite_issue(t.metrics)
            if issue:
                return ("WRONG", "ensemble-metrics", "", issue)
            uri = t.stored_path
        train = frames.build_frame(c.profile)
        return _predict(world, c, train, uri, f"ensemble:{spec['kind']}")
    except Exception as e:  # noqa: BLE001
        kind = "HANDLED" if _clean(e) else "CRASH"
        return (kind, "ensemble-setup", type(e).__name__, str(e), _frame_of(sys.exc_info(), ROOT))
