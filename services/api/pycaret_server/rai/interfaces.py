"""Thin interfaces to features that live (or will live) elsewhere.

- Fairness: FAIRNESS2 (wave 10, not on this base) publishes a stable summary at
  ``pycaret_server.fairness.summary.build_summary(db, trial)`` (``schema
  "mymlflow.fairness.summary"``). When it is present it is used as is; otherwise the summary
  is derived from the group-parity analysis stored on ``trial.fairness``.
- Treatment effect: the uplift analysis (``api/uplift.py``) is stateless; the Responsible AI
  view only says whether the run's data has treatment-like two-valued columns and links there.
- Monitoring: the latest monitoring v2 windows and open alerts of the deployments serving
  this trial's model.
"""

from __future__ import annotations

import logging
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

_log = logging.getLogger(__name__)

#: Word starts of a column name that marks an action someone received (en + es).
TREATMENT_STEMS = (
    "treat", "tratam", "tratad", "promo", "campaign", "campan", "discount", "descuent",
    "offer", "oferta", "coupon", "cupon", "contacted", "contactad", "variant", "voucher",
    "incentive", "incentiv",
)  # fmt: skip

_LEVEL = {"risk": 3, "review": 2, "ok": 1, "unknown": 0}


def fairness_summary(db: Session, trial: Any) -> dict[str, Any]:
    """``{"status", "source", "attributes": [...], ...}``; status ``not_assessed`` when nothing ran."""
    try:
        from pycaret_server.fairness import summary as fsum  # type: ignore[attr-defined]

        out = fsum.build_summary(db, trial)
        if isinstance(out, dict):
            # The stable summary nests the per-attribute rows under ``assessments``; the RAI
            # overview and scorecard read a flat ``attributes`` list (group-parity rows).
            parity = (out.get("assessments") or {}).get("group_parity") or {}
            return {"attributes": list(parity.get("attributes") or []), **out, "source": "fairness_summary"}
    except ImportError:
        pass
    except Exception:  # noqa: BLE001 - fall back to the stored group analysis
        _log.warning("fairness summary failed", exc_info=True)
    stored = getattr(trial, "fairness", None)
    if not isinstance(stored, dict) or not stored.get("attributes"):
        return {"status": "not_assessed", "source": "none", "attributes": []}
    attrs = []
    worst = "unknown"
    for a in stored.get("attributes") or []:
        if not isinstance(a, dict):
            continue
        overall = str(a.get("overall") or "unknown")
        if _LEVEL.get(overall, 0) > _LEVEL.get(worst, 0):
            worst = overall
        attrs.append(
            {
                "column": a.get("column"),
                "overall": overall,
                "is_model_input": bool(a.get("is_model_input")),
                "disparities": a.get("disparities") or {},
                "warnings": list(a.get("warnings") or [])[:5],
            }
        )
    status = {"risk": "flag", "review": "review", "ok": "ok", "unknown": "insufficient"}[worst]
    return {
        "status": status,
        "source": "group_parity",
        "computed_at": stored.get("computed_at"),
        "positive_class": stored.get("positive_class"),
        "rows_scored": stored.get("rows_scored"),
        "attributes": attrs,
    }


def uplift_note(run: Any, df: Any, target: str) -> dict[str, Any]:
    """Treatment-like columns of the run's data (uplift candidates) and where to analyse them."""
    try:
        from pycaret_server.api.uplift import _candidates

        cands = _candidates(df, target)
    except Exception:  # noqa: BLE001 - the note is optional
        cands = []
    # Only columns with a value that reads like "treated" and whose name says it is an action
    # (any yes/no column would otherwise look like an experiment).
    from pycaret_server.whatif.columns import words

    cols = [
        str(c.get("column"))
        for c in cands
        if isinstance(c, dict)
        and c.get("suggested_treated")
        and any(w.startswith(TREATMENT_STEMS) for w in words(str(c.get("column"))))
    ]
    return {
        "available": bool(cols),
        "columns": cols[:5],
        "run_id": getattr(run, "id", None),
        "route": f"/runs/{getattr(run, 'id', '')}/uplift" if cols else None,
    }


def monitoring_snapshot(db: Session, trial: Any) -> list[dict[str, Any]]:
    """Latest monitoring v2 window and open alerts of each live deployment of this model."""
    from pycaret_server.db import Deployment, MonitorAlert, MonitorWindow, Pipeline

    pid = getattr(trial, "fitted_pipeline_id", None)
    pipes = [pid] if pid else []
    stored = getattr(trial, "stored_path", None)
    if stored:
        pipes += list(db.scalars(select(Pipeline.id).where(Pipeline.stored_path == stored)).all())
    if not pipes:
        return []
    deps = db.scalars(
        select(Deployment).where(
            Deployment.pipeline_id.in_(set(pipes)), Deployment.status != "archived"
        )
    ).all()
    out = []
    for d in deps[:5]:
        w = db.scalars(
            select(MonitorWindow)
            .where(MonitorWindow.deployment_id == d.id, MonitorWindow.status == "closed")
            .order_by(MonitorWindow.window_start.desc())
            .limit(1)
        ).first()
        alerts = db.scalars(
            select(MonitorAlert).where(
                MonitorAlert.deployment_id == d.id,
                MonitorAlert.status.in_(("open", "acknowledged")),
            )
        ).all()
        out.append(
            {
                "deployment_id": d.id,
                "endpoint_slug": d.endpoint_slug,
                "window": None
                if w is None
                else {
                    "granularity": w.granularity,
                    "window_start": w.window_start.isoformat(),
                    "metrics": dict(w.metrics or {}),
                    "perf_status": w.perf_status,
                },
                "open_alerts": [
                    {"rule_name": a.rule_name, "metric": a.metric, "last_value": a.last_value}
                    for a in alerts
                ],
            }
        )
    return out
