"""Write a deployment's scored list back to a CRM or store, under the same rules as every other list.

A batch file or a scheduled list is checked in this order: the workspace opt-out list, the
deployment's action rule (yes/no), the stable control group, then the monitoring of the run. A
push to HubSpot, Shopify or WooCommerce goes through the very same code
(:func:`pycaret_server.pred_schedules.runner.score_and_shape`), then writes

* ``score_field``: the model's score (the rule's score, else the prediction), never for control rows;
* ``decision_field``: ``yes`` / ``no`` from the action rule, or ``control`` for the stable control
  group (nobody should be contacted on that value). Without a rule only control rows get it.

People on the opt-out list are never written (and counted). A real push is a ``CrmPushRun`` and
its scored ids are kept with ``source = "crm"``, so real outcomes by id measure it like any list.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

import pandas as pd
from sqlalchemy.orm import Session

from pycaret_server.db import CrmPushRun, DataSource, Deployment
from pycaret_server.pred_schedules import runner

_log = logging.getLogger("pycaret.crmpush")

#: Value written instead of yes/no for the people held out as the control group.
CONTROL_MARKER = "control"
SOURCE = "crm"
SAMPLE_ROWS = 10


@dataclass
class PushSpec:
    id_column: str
    target: str
    id_property: str | None
    score_field: str
    decision_field: str
    control_pct: int = 0


@dataclass
class Plan:
    counts: dict[str, int]
    score_records: list[dict[str, str]]
    decision_records: list[dict[str, str]]
    sample: list[dict[str, Any]]
    shaped: runner.Shaped
    warnings: list[str] = field(default_factory=list)
    has_rule: bool = False

    @property
    def to_write(self) -> int:
        return int(self.counts["to_write"])


def _text_id(value: Any) -> str:
    if value is None or (isinstance(value, float) and value != value):
        return ""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


def _score_text(value: Any) -> str | None:
    if value is None or (isinstance(value, float) and value != value):
        return None
    try:
        return format(float(value), ".4f")
    except (TypeError, ValueError):
        text = str(value).strip()
        return text[:100] or None


def build_plan(
    db: Session,
    d: Deployment,
    ds: DataSource,
    user_id: str | None,
    spec: PushSpec,
    *,
    dry: bool,
) -> Plan:
    """Score the data source and decide what each person gets; writes nothing.

    ``dry`` reads the source as it is and leaves no audit row; a real plan is also the run's
    opt-out audit. Raises ``RunError`` like a scheduled run (missing column, no identity column, ...).
    """
    from pycaret_server import action_monitor
    from pycaret_server.pred_schedules.errors import RunError

    out_spec: dict[str, Any] = {"id_columns": [spec.id_column]}
    if spec.control_pct:
        out_spec["control_pct"] = spec.control_pct
    shaped = runner.score_and_shape(
        db,
        deployment=d,
        ds=ds,
        user_id=user_id,
        out_spec=out_spec,
        preview=dry,
        sample=False,
        want_monitor=True,
        audit_source=SOURCE,
        audit=False,  # the route audits once the push is confirmed and starts
        extra_identity=(spec.id_column,) if spec.id_property == "email" else (),
    )
    mon = shaped.monitor or {}
    scored: pd.DataFrame = mon["scored"]
    rule_cols = mon["rule_cols"]
    control: pd.Series | None = mon["control"]
    if spec.id_column not in scored.columns:
        raise RunError(
            f"the id column {spec.id_column!r} is not in the data",
            code="crm_push_id_column_missing",
            column=spec.id_column,
        )
    score_col = rule_cols["score"] if rule_cols else ("prediction" if "prediction" in scored else None)
    dec_col = rule_cols["decision"] if rule_cols else None
    counts = {"no_id": 0, "duplicate_id": 0, "no_score": 0, "control": 0}
    score_records: list[dict[str, str]] = []
    decision_records: list[dict[str, str]] = []
    sample: list[dict[str, Any]] = []
    seen: set[str] = set()
    writing: set[str] = set()
    for idx in scored.index:
        rid = _text_id(scored.at[idx, spec.id_column])
        if not rid:
            counts["no_id"] += 1
            continue
        if rid in seen:
            counts["duplicate_id"] += 1
            continue
        seen.add(rid)
        held = bool(control.loc[idx]) if control is not None else False
        score = None if score_col is None else _score_text(scored.at[idx, score_col])
        decision = None
        if held:
            counts["control"] += 1
            decision = CONTROL_MARKER
            score = None
        elif dec_col is not None:
            decision = str(scored.at[idx, dec_col])
            if decision not in ("yes", "no"):
                decision = None
        if score is None and decision is None:
            counts["no_score"] += 1
            continue
        if score is not None:
            score_records.append({"id": rid, "value": score})
        if decision is not None:
            decision_records.append({"id": rid, "value": decision})
        writing.add(rid)
        if len(sample) < SAMPLE_ROWS:
            sample.append({"id": rid, "score": score, "decision": decision})
    plan_counts = {
        "rows_read": int(shaped.rows_in + shaped.suppressed),
        "opted_out": int(shaped.suppressed),
        "control": counts["control"],
        "skipped": counts["no_id"] + counts["duplicate_id"] + counts["no_score"],
        "skipped_no_id": counts["no_id"],
        "skipped_duplicate_id": counts["duplicate_id"],
        "skipped_no_score": counts["no_score"],
        "to_write": len(writing),
    }
    plan = Plan(
        counts=plan_counts,
        score_records=score_records,
        decision_records=decision_records,
        sample=sample,
        shaped=shaped,
        warnings=list(shaped.warnings),
        has_rule=rule_cols is not None,
    )
    if rule_cols is None:
        plan.warnings.append("no_action_rule")
    suggested = action_monitor.default_control_pct(db, d)
    if not spec.control_pct and suggested:
        plan.warnings.append("control_group_suggested")
    if not spec.control_pct and _used_control_before(db, d):
        plan.warnings.append("control_group_used_before")
    return plan


def _used_control_before(db: Session, d: Deployment) -> bool:
    from sqlalchemy import select

    from pycaret_server.db import ScoredRow

    return (
        db.scalar(
            select(ScoredRow.id)
            .where(ScoredRow.deployment_id == d.id, ScoredRow.control.is_(True))
            .limit(1)
        )
        is not None
    )


def execute(
    db: Session,
    d: Deployment,
    plan: Plan,
    *,
    driver: Any,
    config: dict[str, Any],
    secret: str | None,
    spec: PushSpec,
    run: CrmPushRun,
) -> dict[str, Any]:
    """Write the plan with ``driver.push`` (one call per field) and keep the run's monitoring.

    Returns the final counts. A rejected key or a rate limit raises ``StoreApiError`` after the
    run row is marked failed: some people may already have been written, which the row says.
    """
    from pycaret_server import action_monitor
    from pycaret_server.datasources.store_common import StoreApiError

    failed_ids: set[str] = set()
    errors: list[dict[str, str]] = []
    try:
        for field_name, records in (
            (spec.decision_field, plan.decision_records),
            (spec.score_field, plan.score_records),
        ):
            if not records:
                continue
            res = driver.push(
                config=config,
                secret_value=secret,
                table=spec.target,
                field_name=field_name,
                records=records,
                id_property=spec.id_property,
            )
            failed_ids.update(res.failed_ids)
            errors.extend({**e, "field": field_name} for e in res.errors)
    except Exception as exc:
        run.status = "failed"
        run.error_code = "crm_push_failed"
        run.counts = {**plan.counts, "written": None, "failed": None}
        run.errors = errors[:20]
        run.finished_at = datetime.now(UTC)
        db.commit()
        _log.warning("crm push %s stopped: %s", run.id, type(exc).__name__)
        raise
    written = plan.to_write - len(failed_ids)
    counts = {**plan.counts, "written": written, "failed": len(failed_ids)}
    run.counts = counts
    run.errors = errors[:20]
    run.status = "succeeded" if not failed_ids else "partial"
    run.finished_at = datetime.now(UTC)
    db.commit()

    mon = plan.shaped.monitor or {}
    scored: pd.DataFrame = mon["scored"]
    if failed_ids:
        ids = scored[spec.id_column].map(_text_id)
        keep = ~ids.isin(failed_ids)
        scored = scored[keep]
        control = mon["control"].loc[scored.index] if mon["control"] is not None else None
        model_input = mon["model_input"].loc[keep.to_numpy()] if len(mon["model_input"]) == len(keep) else mon["model_input"]
    else:
        control, model_input = mon["control"], mon["model_input"]
    info = action_monitor.record_run(
        db,
        d,
        source=SOURCE,
        source_id=run.id,
        model_input=model_input,
        scored=scored,
        rule_cols=mon["rule_cols"],
        id_cols=[spec.id_column],
        control=control,
        user_id=run.created_by,
    )
    try:
        run.monitoring = info
        db.commit()
    except Exception:  # noqa: BLE001 - monitoring never fails the push
        _log.warning("could not store the monitoring summary of crm push %s", run.id, exc_info=True)
        db.rollback()
    return counts
