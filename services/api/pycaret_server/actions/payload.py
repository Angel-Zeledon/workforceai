"""What a rule sends: a compact event (counts, a few sample rows, links) and its message text.

Never the whole result: ``sample`` holds at most ``rule.sample_rows`` rows with
shortened cells, and ``download_url`` points at the full file (login needed).
"""

from __future__ import annotations

from typing import Any

import pandas as pd

from pycaret_server import mailer
from pycaret_server.actions import catalog, conditions, templating
from pycaret_server.actions.conditions import Verdict
from pycaret_server.config import get_settings
from pycaret_server.db import ActionRule, Deployment, PredictionRun, PredictionSchedule
from pycaret_server.pred_schedules import output


def app_link(dep: Deployment) -> str | None:
    base = mailer.web_base_url()
    return f"{base}/deployments/{dep.id}?tab=actions" if base else None


def _cell(v: Any) -> Any:
    v = output.json_cell(v)
    if isinstance(v, str) and len(v) > catalog.CELL_CHARS:
        return v[: catalog.CELL_CHARS - 1] + "\u2026"
    return v


def sample_rows(table: pd.DataFrame | None, n: int) -> tuple[list[str], list[dict[str, Any]]]:
    if table is None or n <= 0:
        return ([str(c) for c in table.columns][: catalog.MAX_COLUMNS] if table is not None else []), []
    n = min(n, catalog.MAX_SAMPLE_ROWS, get_settings().actions_max_sample_rows)
    cols = [str(c) for c in table.columns][: catalog.MAX_COLUMNS]
    head = table.iloc[:n, : len(cols)]
    rows = [{c: _cell(v) for c, v in zip(cols, rec, strict=False)} for rec in head.itertuples(index=False)]
    return cols, rows


def _base(rule: ActionRule, dep: Deployment, trigger: str, *, test: bool = False) -> dict[str, Any]:
    return {
        "test": test,
        "workspace_id": rule.workspace_id,
        "rule": {"id": rule.id, "name": rule.name},
        "event": trigger,
        "deployment": {"id": dep.id, "slug": dep.endpoint_slug},
        "link": app_link(dep),
    }


def prediction_data(
    rule: ActionRule,
    dep: Deployment,
    sched: PredictionSchedule,
    run: PredictionRun,
    table: pd.DataFrame | None,
    verdict: Verdict,
) -> dict[str, Any]:
    cond = dict(rule.condition or {})
    summary = dict((run.details or {}).get("summary") or {})
    cols, rows = sample_rows(table, rule.sample_rows)
    base = mailer.web_base_url()
    data = _base(rule, dep, "prediction.completed")
    n = verdict.count if verdict.count is not None else int(run.rows_out or 0)
    data.update(
        title=f"{rule.name}: {n} rows",
        schedule={"id": sched.id, "name": sched.name},
        run_id=run.id,
        matched_rows=n,
        condition={k: cond[k] for k in ("column", "op", "value", "min_rows") if k in cond},
        summary={k: summary.get(k) for k in ("rows_in", "rows_matched", "rows_out", "change") if k in summary},
        columns=cols,
        sample=rows,
        download_url=f"{base}/api/v1/prediction-runs/{run.id}/download" if base else None,
    )
    return data


def error_data(
    rule: ActionRule, dep: Deployment, *, error_code: str | None, error: str | None, extra: dict[str, Any] | None = None
) -> dict[str, Any]:
    data = _base(rule, dep, "deployment.error")
    data.update(
        title=f"{rule.name}: a deployment error",
        matched_rows=None,
        error_code=error_code,
        error=(error or "")[:300] or None,
        **(extra or {}),
    )
    return data


def event_data(rule: ActionRule, dep: Deployment, trigger: str, payload: dict[str, Any]) -> dict[str, Any]:
    """Compact data of a drift or retraining event."""
    data = _base(rule, dep, trigger)
    if trigger == "drift.alert":
        data.update(
            title=f"{rule.name}: drift detected",
            matched_rows=None,
            drift_score=payload.get("drift_score"),
            max_psi=payload.get("max_psi"),
            psi_threshold=payload.get("psi_threshold"),
            breached_features=list(payload.get("breached_features") or [])[:20],
            alert_id=payload.get("alert_id"),
        )
    else:
        data.update(
            title=f"{rule.name}: retraining finished",
            matched_rows=None,
            status=payload.get("status"),
            primary_metric=payload.get("primary_metric"),
            current_value=payload.get("current_value"),
            candidate_value=payload.get("candidate_value"),
            reason=(payload.get("reason") or "")[:300] or None,
            decision_id=payload.get("decision_id"),
        )
    return data


def summary_text(trigger: str, data: dict[str, Any]) -> str:
    cond = data.get("condition") or {}
    if trigger == "prediction.completed":
        n = data.get("matched_rows") or 0
        what = conditions.describe(trigger, cond)
        return f"{n} rows match {what}" if what else f"{n} rows in the result"
    if trigger == "drift.alert":
        n = len(data.get("breached_features") or [])
        psi = data.get("max_psi")
        tail = f", highest PSI {psi:.2f}" if isinstance(psi, (int, float)) else ""
        return f"drift alert: {n} features moved{tail}"
    if trigger == "retrain.finished":
        return f"retraining finished ({data.get('status')})"
    err = data.get("error_code") or data.get("error") or "unknown error"
    return f"error: {err}"


def values(rule: ActionRule, dep: Deployment, trigger: str, data: dict[str, Any]) -> dict[str, Any]:
    cond = data.get("condition") or {}
    return {
        "rule": rule.name,
        "deployment": dep.endpoint_slug,
        "count": data.get("matched_rows") if data.get("matched_rows") is not None else "",
        "threshold": conditions.describe(trigger, cond),
        "event": trigger,
        "link": data.get("link") or "",
        "summary": summary_text(trigger, data),
    }


def message(rule: ActionRule, dep: Deployment, trigger: str, data: dict[str, Any], kind: str) -> tuple[str, str]:
    """``(text, subject)`` of the chat / email message of this event."""
    vals = values(rule, dep, trigger, data)
    text = templating.render(rule.template or catalog.DEFAULT_TEMPLATE, vals, kind=kind)
    subject = templating.clean(f"{rule.name}: {vals['summary']}")
    return text, subject
