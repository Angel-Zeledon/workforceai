"""Monitoring of how predictions are used: run logs, business ids, real outcomes, control group.

Batch files and scheduled runs are where most people use a model (a weekly
list, not 500 REST calls). After each such run :func:`record_run` keeps

* one ``PredictionLog`` row (``source`` = ``batch`` / ``schedule``) with a
  sample of the scored rows, and checks drift for that run against the
  training data (``drift_monitor.check_run_drift``);
* one ``ScoredRow`` per business id (when the run knows its id columns): what
  the model said, the action rule's yes/no and whether the row was held out
  as a control.

Real outcomes arrive later by the same id (``POST /deployments/{id}/outcomes``)
and :func:`list_results` matches each scored row with the first outcome seen
after it, within a window. A retrain leaves out the rows of ids someone acted
on (:func:`exclude_acted`), so the model does not learn from our own actions.

Everything here is best effort for the run that called it: a failure is
logged and never fails the delivered file.
"""

from __future__ import annotations

import hashlib
import json
import logging
from collections import defaultdict
from datetime import UTC, datetime, timedelta
from typing import Any

import numpy as np
import pandas as pd
from sqlalchemy import false, insert, select
from sqlalchemy.orm import Session

from pycaret_server.db import (
    Deployment,
    PredictionLog,
    PredictionOutcome,
    RetrainDecision,
    Run,
    ScheduledJob,
    ScoredRow,
)

_log = logging.getLogger("pycaret.actmon")

#: Rows of a run kept in its prediction log (drift reads them).
RUN_LOG_SAMPLE_ROWS = 1000
#: Business ids kept per run (the rest are not matched to outcomes).
SCORED_ROWS_MAX = 20_000
#: Outcomes accepted per call.
OUTCOMES_MAX_PER_CALL = 10_000
#: Largest control group, in percent of the rows the rule acts on.
CONTROL_PCT_MAX = 50
#: Control group suggested for retention (churn) lists: the churn use-case template, the
#: customer pack's churn model and its overdue list. Only a suggestion; 0 is allowed.
RETENTION_CONTROL_PCT = 10
#: Outcomes count for a scored row when seen within this many days after it.
DEFAULT_WINDOW_DAYS = 90
#: How far back acted-on ids are left out of a retrain.
EXCLUDE_LOOKBACK_DAYS = 365
#: A retrain never loses more than this share of its rows to the exclusion.
EXCLUDE_MAX_SHARE = 0.5
#: Lists shown by ``list_results``.
LISTS_SHOWN = 10
ID_MAX = 200
_TRUE = {"1", "true", "yes", "si", "sí", "y", "t"}
_FALSE = {"0", "false", "no", "n", "f"}


# ------------------------------------------------------------------ ids


def _hash_id(value: str) -> str:
    return "h:" + hashlib.sha256(value.encode("utf-8")).hexdigest()[:40]


def id_series(df: pd.DataFrame, cols: list[str]) -> pd.Series | None:
    """One text id per row (several id columns are joined with ``|``); ``None`` if a column is missing."""
    if not cols or any(c not in df.columns for c in cols):
        return None
    parts = df[cols].astype(object).where(df[cols].notna(), "")
    if len(cols) == 1:
        return parts[cols[0]].map(lambda v: str(v)[:ID_MAX])
    return parts.astype(str).agg("|".join, axis=1).map(lambda v: v[:ID_MAX])


def _keeps_clear_ids(db: Session, deployment_id: str, cols: list[str]) -> bool:
    """Ids are stored as written unless record keeping hides inputs or masks an id column."""
    from pycaret_server.compliance import records as record_keeping

    cfg = record_keeping.settings_for(db, deployment_id)
    if cfg is None:
        return True
    if not cfg.rk_inputs:
        return False
    masked = {str(c).strip().lower() for c in (cfg.rk_masked_columns or [])}
    return not any(c.strip().lower() in masked for c in cols)


def id_forms(value: str) -> tuple[str, str]:
    """The two ways an id may be stored: as written and hashed."""
    v = str(value)[:ID_MAX]
    return v, _hash_id(v)


# ------------------------------------------------------------ control group


def in_control(scope: str, value: Any, pct: float) -> bool:
    """The one control-group draw of the product: a stable hash of ``scope`` + id.

    A customer is in (or out of) the group on every run of every list that shares
    the scope: batch files, scheduled lists and the customer pack's downloads.
    """
    share = min(float(pct), CONTROL_PCT_MAX) / 100.0
    h = hashlib.sha256(f"{scope}|{value}".encode()).digest()
    return int.from_bytes(h[:4], "big") / 2**32 < share


def control_mask(
    deployment_id: str, ids: pd.Series | None, eligible: pd.Series, pct: int, seed: str
) -> pd.Series:
    """Rows held out on purpose: about ``pct`` % of the ``eligible`` ones.

    With ids the choice is :func:`in_control` on the scope (``deployment_id``, or the
    one :func:`control_scope` gives), so a customer is in (or out of) the control
    group on every run; without ids it is a random draw seeded by the run.
    """
    out = pd.Series(False, index=eligible.index)
    if not pct or pct <= 0 or not bool(eligible.any()):
        return out
    share = min(int(pct), CONTROL_PCT_MAX) / 100.0
    if ids is not None:
        chosen = ids.map(lambda v: in_control(deployment_id, v, pct))
    else:
        seed_int = int.from_bytes(hashlib.sha256(seed.encode()).digest()[:4], "big")
        rng = np.random.default_rng(seed_int)
        chosen = pd.Series(rng.random(len(eligible)) < share, index=eligible.index)
    return (chosen & eligible).astype(bool)


def _training_source(db: Session, d: Deployment) -> Any:
    """The data source ``d`` was trained on (run -> pipeline spec -> dataset), or ``None``."""
    from pycaret_server.db import DataSource, Dataset, Pipeline, PipelineSpec

    run = db.get(Run, d.run_id) if d.run_id else None
    if run is None and d.pipeline_id:
        pipe = db.get(Pipeline, d.pipeline_id)
        if pipe is not None and pipe.origin_run_id:
            run = db.get(Run, pipe.origin_run_id)
    if run is None:
        return None
    ds = None
    spec = db.get(PipelineSpec, run.pipeline_spec_id) if run.pipeline_spec_id else None
    dataset = db.get(Dataset, spec.dataset_id) if spec is not None and spec.dataset_id else None
    if dataset is not None and dataset.data_source_id:
        ds = db.get(DataSource, dataset.data_source_id)
    if ds is None and (run.snapshot or {}).get("data_source_id"):
        ds = db.get(DataSource, run.snapshot["data_source_id"])
    return ds


def _pack_recipe(ds: Any) -> dict[str, Any]:
    recipe = (ds.config or {}).get("customers_recipe") if ds is not None else None
    return recipe if isinstance(recipe, dict) else {}


def default_control_pct(db: Session, d: Deployment) -> int:
    """The control group suggested for the lists of ``d`` (percent; the user may set 0).

    Retention cases start at :data:`RETENTION_CONTROL_PCT` so the effect of acting can
    be measured: the churn use-case template (found through the run's dataset sample)
    and the customer pack's churn model (its training table's recipe). Everything else
    starts at 0. Never raises.
    """
    from pycaret_server.use_case_templates import control_pct_for_sample

    try:
        ds = _training_source(db, d)
        if ds is None:
            return 0
        if _pack_recipe(ds).get("role") == "churn":
            return RETENTION_CONTROL_PCT
        return control_pct_for_sample((ds.config or {}).get("sample_name"))
    except Exception:  # noqa: BLE001
        _log.debug("default control group of deployment %s", d.id, exc_info=True)
        return 0


def control_scope(db: Session, d: Deployment) -> str:
    """The scope of :func:`in_control` for the lists of ``d``.

    A model trained on a customer-pack table shares the scope of the pack's own
    downloads (its orders data source), so the same customers are held out in the
    overdue list and in the model's batch files and scheduled lists. Any other
    deployment uses its own id. Never raises.
    """
    try:
        orders = _pack_recipe(_training_source(db, d)).get("orders_source_id")
        if orders:
            return str(orders)
    except Exception:  # noqa: BLE001
        _log.debug("control scope of deployment %s", d.id, exc_info=True)
    return d.id


def clean_control_pct(value: Any) -> int:
    """A whole percent between 0 and :data:`CONTROL_PCT_MAX`; raises ``ValueError``."""
    if value in (None, ""):
        return 0
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError("control_pct")
    if not 0 <= value <= CONTROL_PCT_MAX:
        raise ValueError("control_pct")
    return int(value)


# --------------------------------------------------------------- recording


def _records(df: pd.DataFrame) -> list[dict[str, Any]]:
    return json.loads(df.to_json(orient="records", date_format="iso", default_handler=str))


def record_run(
    db: Session,
    d: Deployment,
    *,
    source: str,
    source_id: str,
    model_input: pd.DataFrame,
    scored: pd.DataFrame,
    rule_cols: dict[str, str] | None,
    id_cols: list[str] | None,
    listed: pd.Series | None = None,
    control: pd.Series | None = None,
    user_id: str | None = None,
) -> dict[str, Any]:
    """Keep the run's log, its scored ids and check its drift; a summary for the run row.

    ``scored`` has the model's columns (``prediction``, ``probability_*`` and
    the rule's ``decision``) on the input rows' index; ``listed`` marks the
    rows of the delivered list (schedules with filters / top N) and
    ``control`` the rows held out. Commits. Never raises.
    """
    info: dict[str, Any] = {"logged": False, "scored_ids": 0, "drift": None}
    try:
        info["logged"] = _log_run(db, d, source, source_id, model_input, scored, user_id)
        db.commit()
    except Exception:  # noqa: BLE001
        _log.warning("run log for %s %s failed", source, source_id, exc_info=True)
        db.rollback()
    try:
        info["scored_ids"] = _keep_ids(
            db, d, source, source_id, scored, rule_cols, id_cols or [], listed, control
        )
        db.commit()
    except Exception:  # noqa: BLE001
        _log.warning("scored ids for %s %s failed", source, source_id, exc_info=True)
        db.rollback()
    if info["logged"]:
        try:
            from pycaret_server import drift_monitor

            res = drift_monitor.check_run_drift(db, d.id, source_id, user_id)
            info["drift"] = (
                {"report_id": res.report.id, "status": res.report.drift_status}
                if res.report is not None
                else {"reason_code": res.reason_code, "reason_params": res.reason_params}
            )
        except Exception:  # noqa: BLE001
            _log.warning("run drift check for %s %s failed", source, source_id, exc_info=True)
            db.rollback()
    return info


def _log_run(
    db: Session,
    d: Deployment,
    source: str,
    source_id: str,
    model_input: pd.DataFrame,
    scored: pd.DataFrame,
    user_id: str | None,
) -> bool:
    from pycaret_server.billing.account_limits import claim_log_bytes
    from pycaret_server.compliance import records as record_keeping

    n = int(len(model_input))
    if n == 0:
        return False
    take = model_input.index
    if n > RUN_LOG_SAMPLE_ROWS:
        take = model_input.sample(n=RUN_LOG_SAMPLE_ROWS, random_state=0).index
    inputs = record_keeping.stored_inputs(db, d.id, _records(model_input.loc[take]))
    if inputs is not None:
        size = len(json.dumps(inputs, default=str))
        if not claim_log_bytes(db, d.workspace_id, size):
            inputs = None
    out_cols = [
        c
        for c in scored.columns
        if str(c) == "prediction" or str(c).startswith("probability_") or str(c) == "decision"
    ]
    outputs = record_keeping.stored_outputs(db, d.id, _records(scored.loc[take, out_cols]))
    db.add(
        PredictionLog(
            deployment_id=d.id,
            workspace_id=d.workspace_id,
            request_id=source_id,
            n_rows=n,
            latency_ms=None,
            status="ok",
            error=None,
            request_sample=inputs,
            response_sample=outputs[:RUN_LOG_SAMPLE_ROWS] if outputs else None,
            meta={"sampled_rows": int(len(take))},
            user_id=user_id,
            source=source,
        )
    )
    return inputs is not None


def _keep_ids(
    db: Session,
    d: Deployment,
    source: str,
    source_id: str,
    scored: pd.DataFrame,
    rule_cols: dict[str, str] | None,
    id_cols: list[str],
    listed: pd.Series | None,
    control: pd.Series | None,
) -> int:
    ids = id_series(scored, id_cols)
    if ids is None:
        return 0
    clear = _keeps_clear_ids(db, d.id, id_cols)
    key = "|".join(id_cols)[:ID_MAX]
    pred = scored["prediction"] if "prediction" in scored.columns else None
    score = scored[rule_cols["score"]] if rule_cols and rule_cols["score"] in scored else None
    if rule_cols:
        decision = scored[rule_cols["decision"]]
    elif listed is not None:
        decision = listed.map({True: "yes", False: "no"})
    else:
        decision = None
    now = datetime.now(UTC)
    rows: list[dict[str, Any]] = []
    for idx in scored.index[:SCORED_ROWS_MAX]:
        bid = ids.loc[idx]
        if bid == "":
            continue
        s = None if score is None else pd.to_numeric(score.loc[idx], errors="coerce")
        rows.append(
            {
                "deployment_id": d.id,
                "workspace_id": d.workspace_id,
                "source": source,
                "source_id": source_id,
                "id_key": key,
                "business_id": bid if clear else _hash_id(bid),
                "predicted": None if pred is None else str(pred.loc[idx])[:200],
                "score": None if s is None or pd.isna(s) else float(s),
                "decision": None if decision is None else str(decision.loc[idx])[:8],
                "control": bool(control.loc[idx]) if control is not None else False,
                "trial_id": d.trial_id,
                "scored_at": now,
            }
        )
    if rows:
        db.execute(insert(ScoredRow), rows)
    return len(rows)


# ---------------------------------------------------------------- outcomes


def _label(v: Any) -> str:
    if isinstance(v, bool):
        return "1" if v else "0"
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v).strip()[:200]


def same_label(a: Any, b: Any) -> bool:
    """Do two outcome / class values mean the same thing (``1`` = ``yes`` = ``true``)?"""
    x, y = _label(a).casefold(), _label(b).casefold()
    if x == y:
        return True
    if (x in _TRUE and y in _TRUE) or (x in _FALSE and y in _FALSE):
        return True
    try:
        return float(x) == float(y)
    except ValueError:
        return False


def ingest(
    db: Session, d: Deployment, items: list[tuple[str, Any, datetime]], user_id: str | None
) -> dict[str, Any]:
    """Store outcomes ``(business id, value, observed_at)``; how many match a scored id."""
    rows = [
        {
            "deployment_id": d.id,
            "workspace_id": d.workspace_id,
            "business_id": str(bid)[:ID_MAX],
            "value": _label(value),
            "observed_at": when,
            "created_by": user_id,
            "created_at": datetime.now(UTC),
        }
        for bid, value, when in items
    ]
    if rows:
        db.execute(insert(PredictionOutcome), rows)
    known = _known_ids(db, d.id, {str(b)[:ID_MAX] for b, _v, _w in items})
    matched = [b for b, _v, _w in items if str(b)[:ID_MAX] in known]
    unknown = sorted({str(b)[:ID_MAX] for b, _v, _w in items} - known)
    db.commit()
    return {"accepted": len(rows), "matched": len(matched), "unknown_ids": unknown[:20]}


def _known_ids(db: Session, deployment_id: str, ids: set[str]) -> set[str]:
    """The ids (as sent) that some scored row of the deployment has, written or hashed."""
    forms = {f: raw for raw in ids for f in id_forms(raw)}
    found: set[str] = set()
    keys = list(forms)
    for i in range(0, len(keys), 500):
        chunk = keys[i : i + 500]
        for bid in db.scalars(
            select(ScoredRow.business_id)
            .where(ScoredRow.deployment_id == deployment_id, ScoredRow.business_id.in_(chunk))
            .distinct()
        ):
            found.add(forms[bid])
    return found


def _positive_class(d: Deployment) -> str | None:
    rule = d.decision_rule or {}
    pos = rule.get("positive_class")
    return None if pos is None else str(pos)


def list_results(db: Session, d: Deployment, window_days: int = DEFAULT_WINDOW_DAYS) -> dict:
    """How each recent list did: real accuracy and, with a decision, acted vs not vs control."""
    window = timedelta(days=int(window_days))
    lists = db.execute(
        select(ScoredRow.source, ScoredRow.source_id, ScoredRow.scored_at)
        .where(ScoredRow.deployment_id == d.id)
        .group_by(ScoredRow.source, ScoredRow.source_id, ScoredRow.scored_at)
        .order_by(ScoredRow.scored_at.desc())
        .limit(LISTS_SHOWN)
    ).all()
    positive = _positive_class(d)
    total_outcomes = db.scalar(
        select(PredictionOutcome.id).where(PredictionOutcome.deployment_id == d.id).limit(1)
    )
    out: dict[str, Any] = {
        "window_days": int(window_days),
        "positive_class": positive,
        "has_outcomes": total_outcomes is not None,
        "lists": [],
    }
    if not lists:
        return out
    since = min(_aware(r.scored_at) for r in lists)
    by_id: dict[str, list[tuple[datetime, str]]] = defaultdict(list)
    for bid, value, when in db.execute(
        select(PredictionOutcome.business_id, PredictionOutcome.value, PredictionOutcome.observed_at)
        .where(PredictionOutcome.deployment_id == d.id, PredictionOutcome.observed_at >= since)
        .order_by(PredictionOutcome.observed_at.asc())
    ):
        when = _aware(when)
        for form in id_forms(bid):
            by_id[form].append((when, value))
    for src, src_id, scored_at in lists:
        scored_at = _aware(scored_at)
        rows = db.execute(
            select(
                ScoredRow.business_id, ScoredRow.predicted, ScoredRow.decision, ScoredRow.control
            ).where(ScoredRow.deployment_id == d.id, ScoredRow.source_id == src_id)
        ).all()
        out["lists"].append(_summarise(src, src_id, scored_at, rows, by_id, window, positive))
    return out


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)


def _summarise(
    source: str,
    source_id: str,
    scored_at: datetime,
    rows: list[Any],
    by_id: dict[str, list[tuple[datetime, str]]],
    window: timedelta,
    positive: str | None,
) -> dict[str, Any]:
    groups = {
        "acted": {"n": 0, "with_outcome": 0, "positive": 0},
        "not_acted": {"n": 0, "with_outcome": 0, "positive": 0},
        "control": {"n": 0, "with_outcome": 0, "positive": 0},
    }
    has_decision = False
    with_outcome = right = 0
    abs_err: list[float] = []
    for bid, predicted, decision, control in rows:
        value = next(
            (v for when, v in by_id.get(bid, ()) if scored_at <= when <= scored_at + window), None
        )
        if decision in ("yes", "no"):
            has_decision = True
            g = groups["control" if control else ("acted" if decision == "yes" else "not_acted")]
            g["n"] += 1
        else:
            g = None
        if value is None:
            continue
        with_outcome += 1
        if predicted is not None:
            right += int(same_label(predicted, value))
            try:
                abs_err.append(abs(float(predicted) - float(value)))
            except ValueError:
                pass
        if g is not None:
            g["with_outcome"] += 1
            if positive is not None and same_label(value, positive):
                g["positive"] += 1
    for g in groups.values():
        g["rate"] = (g["positive"] / g["with_outcome"]) if positive and g["with_outcome"] else None
    numeric = len(abs_err) == with_outcome and with_outcome > 0
    return {
        "source": source,
        "source_id": source_id,
        "scored_at": scored_at.isoformat(),
        "scored": len(rows),
        "with_outcome": with_outcome,
        "accuracy": (right / with_outcome) if with_outcome and not numeric else None,
        "mae": (sum(abs_err) / len(abs_err)) if numeric else None,
        "groups": groups if has_decision else None,
    }


# --------------------------------------------------------------- retraining


def acted_ids(db: Session, deployment_id: str) -> dict[str, set[str]]:
    """``{id_key: {business ids}}`` of rows the rule said yes to and were not held out."""
    since = datetime.now(UTC) - timedelta(days=EXCLUDE_LOOKBACK_DAYS)
    out: dict[str, set[str]] = defaultdict(set)
    for key, bid in db.execute(
        select(ScoredRow.id_key, ScoredRow.business_id)
        .where(
            ScoredRow.deployment_id == deployment_id,
            ScoredRow.decision == "yes",
            ScoredRow.control == false(),
            ScoredRow.scored_at >= since,
        )
        .distinct()
    ):
        out[key].add(bid)
    return out


def exclude_acted(db: Session, run_id: str | None, df: pd.DataFrame) -> pd.DataFrame:
    """Drop from a retrain's data the rows of ids someone acted on; record how many.

    Only for runs a ``deployment_retrain`` schedule started, when its
    ``exclude_acted`` setting is on (the default) and the data has the id
    columns. Never drops more than :data:`EXCLUDE_MAX_SHARE` of the rows: then
    nothing is dropped and the retrain decision says so.
    """
    if not run_id:
        return df
    run = db.get(Run, run_id)
    snap = (run.snapshot or {}) if run is not None else {}
    if snap.get("triggered_by") != "retrain_schedule" or not snap.get("triggered_by_id"):
        return df
    sched = db.get(ScheduledJob, snap["triggered_by_id"])
    if sched is None or sched.kind != "deployment_retrain" or not sched.target_id:
        return df
    from pycaret_server.retraining import retrain_config

    if not retrain_config(sched.spec).get("exclude_acted", True):
        return df
    groups = acted_ids(db, sched.target_id)
    if not groups:
        return df
    mask = pd.Series(False, index=df.index)
    for key, ids in groups.items():
        ser = id_series(df, key.split("|"))
        if ser is None:
            continue
        hashed = ser.map(_hash_id)
        mask |= ser.isin(ids) | hashed.isin(ids)
    n = int(mask.sum())
    if n == 0:
        return df
    skipped = n > len(df) * EXCLUDE_MAX_SHARE
    decision = db.scalar(
        select(RetrainDecision)
        .where(RetrainDecision.schedule_id == sched.id, RetrainDecision.status == "pending")
        .order_by(RetrainDecision.created_at.desc())
        .limit(1)
    )
    if decision is not None:
        key = "excluded_acted_rows_skipped" if skipped else "excluded_acted_rows"
        decision.action_notes = {**(decision.action_notes or {}), key: n}
        db.commit()
    if skipped:
        _log.info("retrain run %s: %d acted-on rows kept (more than half the data)", run_id, n)
        return df
    _log.info("retrain run %s: left out %d acted-on rows", run_id, n)
    return df.loc[~mask]
