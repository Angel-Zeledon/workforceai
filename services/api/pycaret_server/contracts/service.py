"""Stored data contracts: one per dataset, checked on every change and on a schedule.

The rules themselves are the ones of ``POST /data-contracts/check`` (``data_doctor.contract``),
extended with volume bounds and a freshness SLA. What this module adds is the memory: the
contract is kept, every check is recorded, and a breach (or its end) is announced once:
webhook ``data_contract.breached`` / ``data_contract.recovered``, an email to the contract's
author, and an activity event when that module exists.
"""

from __future__ import annotations

import logging
import time
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from pycaret_server import data_doctor
from pycaret_server.contracts.models import DataContract, DataContractCheck
from pycaret_server.data_doctor import contract as rules
from pycaret_server.db import Dataset, DataSource, ScheduledJob
from pycaret_server.transforms import seams
from pycaret_server.transforms.errors import TransformError

_log = logging.getLogger(__name__)
HISTORY_KEEP = 200
MAX_VIOLATIONS = 50
SPEC_KEYS = ("columns", "min_rows", "max_rows", "max_row_change_pct", "max_age_hours", "date_column", "freshness_sla_hours")


def _now() -> datetime:
    return datetime.now(UTC)


def _aware(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def iso(dt: datetime | None) -> str | None:
    dt = _aware(dt)
    return dt.isoformat() if dt else None


# ------------------------------------------------------------------ definition


def normalize_spec(raw: Any) -> dict[str, Any]:
    """The stored spec (only known keys); raises ``contract_invalid`` with the problems."""
    problems = rules.validate_contract(raw)
    if problems:
        raise TransformError("contract_invalid", "the data contract is not valid", problems=problems)
    spec = {k: raw[k] for k in SPEC_KEYS if k in raw and raw[k] is not None}
    if not spec or (set(spec) == {"columns"} and not spec["columns"]):
        raise TransformError("contract_invalid", "the data contract is not valid", problems=["a contract needs at least one rule"])
    return spec


def contract_count(db: Session, workspace_id: str) -> int:
    return int(db.scalar(select(func.count()).select_from(DataContract).where(DataContract.workspace_id == workspace_id)) or 0)


def _cap(db: Session, workspace_id: str) -> int | None:
    from pycaret_server.billing import plans

    _plan, lim = plans._workspace_limits(db, workspace_id)  # noqa: SLF001
    return getattr(lim, "max_data_contracts", None) if lim is not None else None


def get(db: Session, ds_id: str) -> DataContract | None:
    return db.scalar(select(DataContract).where(DataContract.data_source_id == ds_id))


def upsert(db: Session, ds: DataSource, user_id: str | None, body: dict[str, Any]) -> DataContract:
    spec = normalize_spec(body.get("spec"))
    c = get(db, ds.id)
    if c is None:
        cap = _cap(db, ds.workspace_id)
        used = contract_count(db, ds.workspace_id)
        if cap is not None and used >= cap:
            raise TransformError(
                "contract_limit_reached", "this workspace reached the data contracts the evaluation allows", used=used, limit=cap
            )
        c = DataContract(workspace_id=ds.workspace_id, data_source_id=ds.id, spec=spec, created_by=user_id, breach_checks=0)
        db.add(c)
    c.spec = spec
    if body.get("enabled") is not None:
        c.enabled = bool(body["enabled"])
    if body.get("check_on_refresh") is not None:
        c.check_on_refresh = bool(body["check_on_refresh"])
    alerts = body.get("alerts")
    if isinstance(alerts, dict):
        c.alerts = {"webhook": bool(alerts.get("webhook", True)), "email": bool(alerts.get("email", True))}
    elif c.alerts is None:
        c.alerts = {"webhook": True, "email": True}
    db.commit()
    db.refresh(c)
    return c


# ------------------------------------------------------------------ freshness


def data_as_of(db: Session, ds: DataSource) -> datetime | None:
    """When the data was last brought up to date: the newest successful refresh, check or version."""
    cands: list[datetime | None] = [_aware(ds.last_refresh_at), _aware(ds.created_at)]
    if ds.last_refresh_status == "ok":
        cands.append(_aware(ds.last_checked_at))
    newest = db.scalar(select(func.max(Dataset.created_at)).where(Dataset.data_source_id == ds.id, Dataset.status != "held"))
    cands.append(_aware(newest))
    up = (ds.config or {}).get("uploaded_at") or (ds.config or {}).get("refreshed_at")
    if isinstance(up, str):
        try:
            cands.append(_aware(datetime.fromisoformat(up)))
        except ValueError:
            pass
    got = [c for c in cands if c is not None]
    return max(got) if got else None


def freshness_of(db: Session, ds: DataSource, c: DataContract | None) -> dict[str, Any]:
    """``{status, age_hours, sla_hours, as_of}``: the badge shown on datasets."""
    asof = data_as_of(db, ds)
    sla = (c.spec or {}).get("freshness_sla_hours") if c is not None and c.enabled else None
    if asof is None:
        return {"status": "unknown", "age_hours": None, "sla_hours": sla, "as_of": None}
    age = round((_now() - asof).total_seconds() / 3600, 2)
    status = "no_sla" if sla is None else ("stale" if age > float(sla) else "fresh")
    return {"status": status, "age_hours": age, "sla_hours": sla, "as_of": iso(asof)}


# ------------------------------------------------------------------ checking


def _frame(db: Session, ds: DataSource):  # noqa: ANN202
    from pycaret_server.api.data_sources import read_source_frame

    return read_source_frame(db, ds)


def check(db: Session, c: DataContract, ds: DataSource, *, trigger: str = "manual") -> DataContractCheck:
    """Evaluate the contract now, record the check, announce a change of state."""
    t0 = time.monotonic()
    now = _now()
    prior_status = c.last_status
    prior_codes = {v.get("code") for v in (c.last_violations or []) if v.get("severity") == "error"}
    violations: list[dict[str, Any]] = []
    status = "ok"
    rows: int | None = None
    asof = data_as_of(db, ds)
    age = round((now - asof).total_seconds() / 3600, 2) if asof else None
    try:
        df = _frame(db, ds)
        rows = int(len(df))
        if rows > data_doctor.MAX_ROWS:
            df = df.sample(n=data_doctor.MAX_ROWS, random_state=0)
        violations = rules.check_contract(df, c.spec, now, total_rows=rows, previous_rows=c.last_rows, data_as_of=asof)
        status = "breached" if any(v["severity"] == "error" for v in violations) else "ok"
    except Exception as exc:  # noqa: BLE001 - an unreadable dataset is itself a breach worth knowing about
        _log.warning("contract check of %s could not read the data: %s", ds.id, type(exc).__name__)
        status = "error"
        violations = [
            {
                "code": "contract_unreadable", "column": None, "severity": "error", "count": 0,
                "message": "The dataset could not be read for the check.",
                "message_es": "No se pudo leer el dataset para la comprobación.",
            }
        ]
    violations = violations[:MAX_VIOLATIONS]
    snap = db.scalar(select(func.max(Dataset.version)).where(Dataset.data_source_id == ds.id))
    row = DataContractCheck(
        contract_id=c.id, workspace_id=c.workspace_id, data_source_id=ds.id, dataset_version=snap, trigger=trigger,
        status=status, rows=rows, age_hours=age, violations=violations, alerted=False,
        duration_ms=round((time.monotonic() - t0) * 1000, 1), created_at=now,
    )
    c.last_status, c.last_checked_at, c.last_violations, c.age_hours = status, now, violations, age
    if rows is not None:
        c.last_rows = rows
    codes = {v["code"] for v in violations if v["severity"] == "error"}
    bad = status in ("breached", "error")
    if bad and c.breach_since is None:
        c.breach_since = now
    c.breach_checks = (c.breach_checks or 0) + 1 if bad else 0
    announce = bad and (prior_status not in ("breached", "error") or codes != prior_codes)
    recovered = (not bad) and prior_status in ("breached", "error")
    if recovered:
        c.breach_since = None
    row.alerted = bool(announce or recovered)
    db.add(row)
    db.commit()
    _prune(db, c.id)
    if announce:
        c.last_alerted_at = now
        db.commit()
        _alert(db, c, ds, "breached", violations)
    elif recovered:
        _alert(db, c, ds, "recovered", [])
    return row


def _prune(db: Session, contract_id: str) -> None:
    ids = list(
        db.scalars(
            select(DataContractCheck.id).where(DataContractCheck.contract_id == contract_id)
            .order_by(DataContractCheck.created_at.desc()).offset(HISTORY_KEEP)
        )
    )
    if ids:
        for r in db.scalars(select(DataContractCheck).where(DataContractCheck.id.in_(ids))):
            db.delete(r)
        db.commit()


def _alert(db: Session, c: DataContract, ds: DataSource, kind: str, violations: list[dict[str, Any]]) -> None:
    alerts = c.alerts or {"webhook": True, "email": True}
    payload = {
        "workspace_id": c.workspace_id, "data_source_id": ds.id, "name": ds.name, "contract_id": c.id,
        "event": kind, "notify_user_id": c.created_by,
        "violations": [{k: v.get(k) for k in ("code", "column", "severity", "count", "message")} for v in violations[:10]],
        "breach_since": iso(c.breach_since),
    }
    try:
        from pycaret_server import notifications

        if alerts.get("webhook", True):
            notifications._fire_webhook(f"data_contract.{kind}", payload)  # noqa: SLF001
        if alerts.get("email", True):
            notifications._send_email(db, f"data_contract_{kind}", payload)  # noqa: SLF001
    except Exception:  # noqa: BLE001 - an alert never fails the check
        _log.warning("contract alert for %s failed", ds.id, exc_info=True)
    seams.emit_activity(db, c.workspace_id, f"data_contract.{kind}", data_source_id=ds.id, contract_id=c.id)


def check_after_change(db: Session, ds: DataSource, *, trigger: str) -> DataContractCheck | None:
    """Called after a refresh or a model run: check the dataset's contract when it asks for that."""
    c = get(db, ds.id)
    if c is None or not c.enabled or not c.check_on_refresh:
        return None
    return check(db, c, ds, trigger=trigger)


def run_scheduled(job_id: str) -> None:
    """Scheduler tick of a ``data_contract_check`` job (target = the contract)."""
    from pycaret_server.db import get_session

    with get_session() as s:
        sched = s.get(ScheduledJob, job_id)
        if sched is None or not sched.enabled:
            return
        sched.last_run_at = _now()
        c = s.get(DataContract, sched.target_id or "")
        ds = s.get(DataSource, c.data_source_id) if c is not None else None
        if c is None or ds is None or not c.enabled:
            sched.last_status, sched.last_error = "skipped", "contract_not_found"
            s.commit()
            return
        row = check(s, c, ds, trigger="schedule")
        sched = s.get(ScheduledJob, job_id)
        if sched is not None:
            sched.last_status = "error" if row.status == "error" else "ok"
            sched.last_error = None
            s.commit()


def schedule_job_of(db: Session, c: DataContract) -> ScheduledJob | None:
    return db.scalar(select(ScheduledJob).where(ScheduledJob.kind == "data_contract_check", ScheduledJob.target_id == c.id))


# ------------------------------------------------------------------ views


def contract_json(db: Session, c: DataContract, ds: DataSource | None = None) -> dict[str, Any]:
    from pycaret_server.api.data_refresh import next_run_at

    ds = ds or db.get(DataSource, c.data_source_id)
    job = schedule_job_of(db, c)
    spec = (job.spec or {}) if job else {}
    return {
        "id": c.id, "workspace_id": c.workspace_id, "data_source_id": c.data_source_id,
        "data_source_name": ds.name if ds is not None else None, "spec": c.spec, "enabled": c.enabled,
        "check_on_refresh": c.check_on_refresh, "alerts": c.alerts or {"webhook": True, "email": True},
        "last_status": c.last_status, "last_checked_at": iso(c.last_checked_at), "last_violations": c.last_violations or [],
        "last_rows": c.last_rows, "breach_since": iso(c.breach_since), "breach_checks": c.breach_checks,
        "last_alerted_at": iso(c.last_alerted_at), "age_hours": c.age_hours,
        "freshness": freshness_of(db, ds, c) if ds is not None else None,
        "schedule": {
            "frequency": spec.get("frequency", "off") if job and job.enabled else "off",
            "hour": spec.get("hour"), "weekday": spec.get("weekday"),
            "next_run_at": next_run_at(job.schedule, job.enabled) if job else None,
            "last_status": job.last_status if job else None,
        },
        "created_at": iso(c.created_at), "updated_at": iso(c.updated_at),
    }


def check_json(r: DataContractCheck) -> dict[str, Any]:
    return {
        "id": r.id, "status": r.status, "trigger": r.trigger, "rows": r.rows, "age_hours": r.age_hours,
        "dataset_version": r.dataset_version, "violations": r.violations or [], "alerted": r.alerted,
        "duration_ms": r.duration_ms, "created_at": iso(r.created_at),
    }


def overview(db: Session, workspace_id: str) -> list[dict[str, Any]]:
    """Freshness of every dataset (the badge on the datasets list)."""
    contracts = {c.data_source_id: c for c in db.scalars(select(DataContract).where(DataContract.workspace_id == workspace_id))}
    out = []
    for ds in db.scalars(select(DataSource).where(DataSource.workspace_id == workspace_id).order_by(DataSource.name)):
        c = contracts.get(ds.id)
        out.append({
            "data_source_id": ds.id, "name": ds.name, **freshness_of(db, ds, c),
            "contract_status": c.last_status if c is not None else None, "has_contract": c is not None,
        })
    return out
