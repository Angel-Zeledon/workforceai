"""Fairness over time: a scheduled check of a deployment's recent decisions.

Rows are the latest scored row per business id in the window (batch files and
scheduled runs, see ``ScoredRow``) that carry a ``decision``. The protected
columns come only from a test-only data source joined by id; real outcomes (if
sent) come from ``PredictionOutcome``. A flag that the previous stored check did
not have raises the ``fairness.flag`` webhook (and the email hook).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import numpy as np
import pandas as pd
from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server.db import (
    Deployment,
    FairnessCheck,
    PredictionOutcome,
    ScheduledJob,
    ScoredRow,
)
from pycaret_server.fairness import decision_level as D
from pycaret_server.fairness import lending as L

_log = logging.getLogger(__name__)

KIND = "fairness_check"
DEFAULT_WINDOW_DAYS = 30
DEFAULT_MIN_ROWS = 100
MAX_ROWS = 20000
DEFAULT_INTERVAL_SECONDS = 24 * 3600


@dataclass
class CheckResult:
    check: FairnessCheck | None
    reason: str | None = None
    reason_code: str | None = None


def schedule_for(db: Session, deployment_id: str) -> ScheduledJob | None:
    return db.scalars(
        select(ScheduledJob)
        .where(ScheduledJob.kind == KIND, ScheduledJob.target_id == deployment_id)
        .order_by(ScheduledJob.created_at.desc())
        .limit(1)
    ).first()


def config(spec: dict[str, Any] | None) -> dict[str, Any]:
    s = dict(spec or {})

    def _int(key: str, default: int, lo: int, hi: int) -> int:
        v = s.get(key)
        if isinstance(v, bool) or not isinstance(v, int):
            return default
        return max(lo, min(hi, v))

    return {
        "columns": [dict(c) for c in s.get("columns") or [] if isinstance(c, dict) and c.get("column")],
        "custom_groups": [dict(c) for c in s.get("custom_groups") or [] if isinstance(c, dict)],
        "test_only": dict(s["test_only"]) if isinstance(s.get("test_only"), dict) else None,
        "favourable": "no" if s.get("favourable") == "no" else "yes",
        "window_days": _int("window_days", DEFAULT_WINDOW_DAYS, 1, 365),
        "min_rows": _int("min_rows", DEFAULT_MIN_ROWS, 20, MAX_ROWS),
        "min_group_rows": _int("min_group_rows", D.MIN_GROUP_ROWS, 10, 1000),
        "reference_group": s.get("reference_group") if isinstance(s.get("reference_group"), str) else None,
    }


def flag_key(f: dict[str, Any]) -> str:
    return f"{f.get('attribute')}|{f.get('group')}|{f.get('measure')}"


def _scored_frame(db: Session, dep: Deployment, since: datetime) -> pd.DataFrame:
    rows = db.scalars(
        select(ScoredRow)
        .where(
            ScoredRow.deployment_id == dep.id,
            ScoredRow.scored_at >= since,
            ScoredRow.control.is_(False),
            ScoredRow.decision.in_(("yes", "no")),
        )
        .order_by(ScoredRow.scored_at.desc())
        .limit(MAX_ROWS * 2)
    ).all()
    seen: set[str] = set()
    data = []
    for r in rows:
        if r.business_id in seen:
            continue
        seen.add(r.business_id)
        data.append({"business_id": r.business_id, "decision": r.decision})
        if len(data) >= MAX_ROWS:
            break
    return pd.DataFrame(data, columns=["business_id", "decision"])


def _outcomes(db: Session, dep: Deployment, ids: list[str]) -> dict[str, str]:
    """Latest real outcome per scored id (an id kept hashed also matches its clear outcome)."""
    from pycaret_server.action_monitor import _hash_id

    best: dict[str, tuple[datetime, str]] = {}

    def keep(key: str, o: PredictionOutcome) -> None:
        cur = best.get(key)
        if cur is None or o.observed_at > cur[0]:
            best[key] = (o.observed_at, o.value)

    hashed = any(i.startswith("h:") for i in ids)
    if hashed:
        for o in db.scalars(
            select(PredictionOutcome).where(PredictionOutcome.deployment_id == dep.id).limit(200000)
        ):
            keep(o.business_id, o)
            keep(_hash_id(o.business_id), o)
    else:
        for i in range(0, len(ids), 500):
            for o in db.scalars(
                select(PredictionOutcome).where(
                    PredictionOutcome.deployment_id == dep.id,
                    PredictionOutcome.business_id.in_(ids[i : i + 500]),
                )
            ):
                keep(o.business_id, o)
    return {k: v[1] for k, v in best.items()}


def _with_hashed_ids(ext: pd.DataFrame, id_col: str) -> pd.DataFrame:
    """Test-only rows under both id forms: ids are stored hashed when record keeping hides them."""
    from pycaret_server.action_monitor import _hash_id

    h = ext.copy()
    h[id_col] = h[id_col].map(_hash_id)
    return pd.concat([ext, h], ignore_index=True)

def run_check(
    db: Session,
    deployment_id: str,
    spec: dict[str, Any] | None,
    *,
    source: str = "scheduled",
) -> CheckResult:
    """Compute, store and announce one check. Nothing is stored when no row can be scored."""
    dep = db.get(Deployment, deployment_id)
    if dep is None:
        return CheckResult(None, "deployment not found", "fairness_no_decision_data")
    cfg = config(spec)
    if not cfg["test_only"] or not (cfg["columns"] or cfg["custom_groups"]):
        return CheckResult(None, "no protected columns configured", "fairness_monitor_needs_columns")
    ext = L.load_test_only(db, cfg["test_only"], dep.workspace_id)
    test_cols = {str(c) for c in cfg["test_only"].get("columns") or []}
    bad = D.validate_custom_groups(cfg["custom_groups"], test_cols)
    if bad:
        return CheckResult(None, bad, "fairness_custom_group_invalid")
    since = datetime.now(UTC) - timedelta(days=cfg["window_days"])
    frame = _scored_frame(db, dep, since)
    if len(frame) < cfg["min_rows"]:
        return CheckResult(
            None,
            f"only {len(frame)} decisions in the last {cfg['window_days']} days "
            f"(need {cfg['min_rows']})",
            "fairness_no_decision_data",
        )
    rule = dict(dep.decision_rule or {})
    positive = rule.get("positive_class")
    ext = _with_hashed_ids(ext, str(cfg["test_only"]["id_column"]))
    frame, test_info = L.join_test_only(frame, frame["business_id"], ext, cfg["test_only"])
    fav = cfg["favourable"]
    decided_yes = (frame["decision"] == "yes").to_numpy()
    fav_pred = decided_yes if fav == "yes" else ~decided_yes
    fav_true = known = None
    n_known = 0
    if positive is not None:
        got = _outcomes(db, dep, frame["business_id"].tolist())
        known = frame["business_id"].isin(list(got)).to_numpy()
        n_known = int(known.sum())
        actual_pos = np.array([got.get(b) == str(positive) for b in frame["business_id"]], dtype=bool)
        fav_true = actual_pos if fav == "yes" else ~actual_pos
        if n_known == 0:
            fav_true = known = None
    specs = L.attribute_specs(cfg["columns"], cfg["custom_groups"], test_cols)
    attributes = L.assess(
        frame,
        specs,
        fav_pred,
        fav_true,
        known,
        min_rows=cfg["min_group_rows"],
        reference_group=cfg["reference_group"],
        inputs=set(),
    )
    cutoff = {"source": "deployment_rule" if rule else "none", "threshold": rule.get("threshold")}
    result = L.result_envelope(
        source="production",
        positive_class=None if positive is None else str(positive),
        favourable=fav,
        cutoff=cutoff,
        rows_scored=len(frame),
        min_rows=cfg["min_group_rows"],
        test_info=test_info,
        attributes=attributes,
    )
    result["window"] = {"days": cfg["window_days"], "from": since.isoformat(timespec="seconds")}
    result["outcomes_known"] = n_known
    prev = db.scalars(
        select(FairnessCheck)
        .where(FairnessCheck.deployment_id == dep.id)
        .order_by(FairnessCheck.created_at.desc())
        .limit(1)
    ).first()
    prev_keys = {flag_key(f) for f in (prev.summary or {}).get("flags", [])} if prev else set()
    new_flags = [f for f in result["flags"] if flag_key(f) not in prev_keys]
    check = FairnessCheck(
        workspace_id=dep.workspace_id,
        deployment_id=dep.id,
        trial_id=dep.trial_id,
        source=source,
        status=result["status"],
        rows_scored=len(frame),
        flags=result["flags"],
        new_flags=new_flags,
        summary=result,
    )
    db.add(check)
    db.flush()
    if new_flags:
        from pycaret_server.notifications import notify_fairness_flag

        notify_fairness_flag(db, check)
    db.commit()
    db.refresh(check)
    return CheckResult(check)


def serialise(check: FairnessCheck, *, full: bool = False) -> dict[str, Any]:
    out = {
        "id": check.id,
        "deployment_id": check.deployment_id,
        "trial_id": check.trial_id,
        "source": check.source,
        "status": check.status,
        "rows_scored": check.rows_scored,
        "flags": list(check.flags or []),
        "new_flags": list(check.new_flags or []),
        "notifications": dict(check.notifications or {}),
        "created_at": check.created_at.isoformat() if check.created_at else None,
    }
    if full:
        out["summary"] = dict(check.summary or {})
    return out
