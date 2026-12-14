"""Run suites, gate the stages of a data source's life, count against the evaluation caps."""

from __future__ import annotations

import hashlib
import json
import logging
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

import pandas as pd
from fastapi import status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from pycaret_server.billing import plans
from pycaret_server.dataval import frames, rules
from pycaret_server.dataval.models import DataSuite, DataSuiteRun
from pycaret_server.db import Dataset, DataSource
from pycaret_server.errors import ApiError

_log = logging.getLogger(__name__)

STAGES = ("ingest", "refresh", "train", "batch_score", "schedule")
RUN_STAGES = (*STAGES, "manual")
POLICIES = ("off", "warn", "block")
MAX_NAME = 80


def default_policy() -> dict[str, str]:
    return {s: "warn" for s in STAGES}


def normalize_policy(raw: Any) -> dict[str, str]:
    out = default_policy()
    if raw is None:
        return out
    if not isinstance(raw, dict):
        raise rules.RuleInvalid("policy must be an object")
    for k, v in raw.items():
        if k not in STAGES:
            raise rules.RuleInvalid(f"unknown stage {str(k)[:30]!r}")
        if v not in POLICIES:
            raise rules.RuleInvalid("a stage policy is off, warn or block")
        out[k] = v
    return out


def fingerprint(suite: DataSuite) -> str:
    blob = json.dumps([suite.rules, suite.reference_dataset_id], sort_keys=True, default=str)
    return hashlib.sha256(blob.encode()).hexdigest()


# ------------------------------------------------------------------------ limits


def _limits(db: Session, workspace_id: str):
    _plan, limits = plans._workspace_limits(db, workspace_id)
    return limits


def suite_count(db: Session, workspace_id: str) -> int:
    return int(
        db.scalar(select(func.count()).select_from(DataSuite).where(DataSuite.workspace_id == workspace_id))
        or 0
    )


def check_suite_create(db: Session, workspace_id: str) -> None:
    limits = _limits(db, workspace_id)
    cap = getattr(limits, "max_validation_suites", None) if limits else None
    if cap is None:
        return
    used = suite_count(db, workspace_id)
    if used >= cap:
        raise ApiError(
            status.HTTP_402_PAYMENT_REQUIRED,
            "validation_suite_limit",
            f"This workspace already has {used} of the {cap} validation suites the evaluation "
            "allows. Delete one, or ask sales@mlflow.es for a license (no limits).",
            used=used,
            cap=cap,
        )


def _midnight() -> datetime:
    return datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)


def runs_today(db: Session, workspace_id: str) -> int:
    return int(
        db.scalar(
            select(func.count())
            .select_from(DataSuiteRun)
            .where(DataSuiteRun.workspace_id == workspace_id, DataSuiteRun.created_at >= _midnight())
        )
        or 0
    )


def daily_cap(db: Session, workspace_id: str) -> int | None:
    limits = _limits(db, workspace_id)
    return getattr(limits, "max_validation_runs_per_day", None) if limits else None


def daily_exhausted(db: Session, workspace_id: str) -> int | None:
    cap = daily_cap(db, workspace_id)
    if cap is not None and runs_today(db, workspace_id) >= cap:
        return int(cap)
    return None


def check_daily_runs(db: Session, workspace_id: str) -> None:
    cap = daily_exhausted(db, workspace_id)
    if cap is not None:
        raise ApiError(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "validation_daily_run_limit",
            f"This workspace ran its {cap} validation runs for today (evaluation limit). "
            "The counter starts again at 00:00 UTC, or ask sales@mlflow.es for a license.",
            cap=cap,
        )


# --------------------------------------------------------------------- evaluation


def suites_of(db: Session, data_source_id: str, *, enabled_only: bool = True) -> list[DataSuite]:
    q = select(DataSuite).where(DataSuite.data_source_id == data_source_id).order_by(DataSuite.created_at)
    if enabled_only:
        q = q.where(DataSuite.enabled.is_(True))
    return list(db.scalars(q).all())


def _reference_loader(db: Session, ds: DataSource, suite: DataSuite, snap: Dataset | None):
    def load() -> pd.DataFrame | None:
        ref_id = suite.reference_dataset_id or (snap.parent_id if snap is not None else None)
        if not ref_id:
            from pycaret_server import data_refresh

            active = data_refresh.active_snapshot(db, ds)
            ref_id = active.parent_id if active is not None else None
        ref = db.get(Dataset, ref_id) if ref_id else None
        if ref is None or ref.data_source_id != ds.id:
            return None
        got = frames.read_version(db, ds, ref)
        return got[0] if got else None

    return load


def evaluate_suite(
    db: Session,
    suite: DataSuite,
    ds: DataSource,
    *,
    stage: str,
    df: pd.DataFrame | None = None,
    sampled: bool = False,
    snap: Dataset | None = None,
    user_id: str | None = None,
    notify: bool = True,
    commit: bool = True,
) -> DataSuiteRun:
    """Evaluate ``suite`` and store the run. Reading problems become a run with status ``error``."""
    from pycaret_server import data_refresh

    t0 = time.monotonic()
    if snap is None and df is None:
        snap = data_refresh.active_snapshot(db, ds)
    policy = (suite.policy or {}).get(stage, "warn") if stage != "manual" else "warn"
    run = DataSuiteRun(
        workspace_id=suite.workspace_id,
        suite_id=suite.id,
        data_source_id=ds.id,
        dataset_id=snap.id if snap is not None else None,
        stage=stage,
        status="error",
        fingerprint=fingerprint(suite),
        results=[],
        created_by=user_id,
    )
    prev = db.scalar(
        select(DataSuiteRun.status)
        .where(DataSuiteRun.suite_id == suite.id)
        .order_by(DataSuiteRun.created_at.desc())
        .limit(1)
    )
    try:
        if df is None:
            df, sampled = frames.read_current(db, ds, snap)
        produced = snap.created_at if snap is not None else (ds.last_refresh_at or ds.created_at)
        ctx = rules.Context(
            now=datetime.now(UTC),
            produced_at=produced,
            reference=_reference_loader(db, ds, suite, snap),
        )
        status_, results = rules.evaluate_all(df, list(suite.rules or []), ctx)
        run.status = status_
        run.results = results
        run.rows_checked = int(len(df))
        run.sampled = bool(sampled)
        run.passed = sum(1 for r in results if r["status"] == "pass")
        run.warned = sum(1 for r in results if r["status"] == "warn")
        run.failed = sum(1 for r in results if r["status"] == "fail")
        run.blocked = status_ == "fail" and policy == "block"
    except ApiError as exc:
        run.error = exc.code
    except Exception as exc:  # noqa: BLE001 - recorded, never raised into a refresh or a run
        _log.warning("suite %s could not run: %s", suite.id, type(exc).__name__, exc_info=True)
        run.error = "validation_failed_to_run"
    run.duration_ms = round((time.monotonic() - t0) * 1000, 1)
    db.add(run)
    if getattr(suite, "quarantine_enabled", False) and run.failed and isinstance(df, pd.DataFrame):
        try:
            from pycaret_server.dataval import quarantine

            db.flush()
            run.quarantined = quarantine.capture(
                db, suite, run, df, dataset_id=snap.id if snap is not None else None
            )
        except Exception:  # noqa: BLE001 - setting rows aside never fails a run
            _log.warning("suite %s could not quarantine rows", suite.id, exc_info=True)
    if commit:
        db.commit()
        db.refresh(run)
    else:
        db.flush()
    if notify and stage != "manual" and run.status in ("warn", "fail") and prev != run.status:
        send_alert(db, suite, ds, run)
    return run


def send_alert(db: Session, suite: DataSuite, ds: DataSource, run: DataSuiteRun) -> dict[str, str]:
    from pycaret_server import notifications

    failing = [r for r in run.results or [] if r["status"] != "pass"]
    payload = {
        "workspace_id": suite.workspace_id,
        "data_source_id": ds.id,
        "name": ds.name,
        "suite_id": suite.id,
        "suite": suite.name,
        "run_id": run.id,
        "stage": run.stage,
        "status": run.status,
        "blocked": run.blocked,
        "failed": run.failed,
        "warned": run.warned,
        "rules": [
            {"rule_id": r.get("rule_id"), "type": r.get("type"), "status": r["status"], "message": r.get("message")}
            for r in failing[:10]
        ],
        "notify_user_id": suite.created_by,
    }
    name = "data_validation.failed" if run.status == "fail" else "data_validation.warning"
    return {
        "webhook": notifications._fire_webhook(name, payload),  # noqa: SLF001
        "email": notifications._send_email(db, "data_validation_failed", payload),  # noqa: SLF001
    }


# -------------------------------------------------------------------------- gates


@dataclass
class GateResult:
    runs: list[DataSuiteRun] = field(default_factory=list)
    blocked: list[DataSuiteRun] = field(default_factory=list)
    skipped_cap: bool = False


def _cacheable(suite: DataSuite) -> bool:
    return not any(r.get("type") == "freshness" for r in suite.rules or [])


def gate(
    db: Session,
    ds: DataSource,
    *,
    stage: str,
    df: pd.DataFrame | None = None,
    snap: Dataset | None = None,
    user_id: str | None = None,
    commit: bool = True,
) -> GateResult:
    """Evaluate every enabled suite of ``ds`` whose policy for ``stage`` is not ``off``.

    Never raises: a stage that cannot be checked (cap used up, data unreadable) passes through.
    """
    out = GateResult()
    try:
        from pycaret_server import data_refresh

        if snap is None and df is None:
            snap = data_refresh.active_snapshot(db, ds)
        for suite in suites_of(db, ds.id):
            policy = (suite.policy or {}).get(stage, "warn")
            if policy == "off":
                continue
            if df is None and snap is not None and _cacheable(suite):
                cached = db.scalars(
                    select(DataSuiteRun)
                    .where(
                        DataSuiteRun.suite_id == suite.id,
                        DataSuiteRun.dataset_id == snap.id,
                        DataSuiteRun.fingerprint == fingerprint(suite),
                        DataSuiteRun.status != "error",
                    )
                    .order_by(DataSuiteRun.created_at.desc())
                    .limit(1)
                ).first()
                if cached is not None:
                    out.runs.append(cached)
                    if cached.status == "fail" and policy == "block":
                        out.blocked.append(cached)
                    continue
            if daily_exhausted(db, ds.workspace_id) is not None:
                out.skipped_cap = True
                continue
            run = evaluate_suite(
                db, suite, ds, stage=stage, df=df, snap=snap, user_id=user_id, commit=commit
            )
            out.runs.append(run)
            if run.blocked:
                out.blocked.append(run)
    except Exception:  # noqa: BLE001
        _log.warning("data validation gate %s on %s failed", stage, ds.id, exc_info=True)
        if not commit:
            raise  # the caller's savepoint undoes it; the refresh carries on
        try:
            db.rollback()
        except Exception:  # noqa: BLE001
            pass
    return out


def enforce(db: Session, ds: DataSource, *, stage: str, **kw: Any) -> GateResult:
    """:func:`gate`, then 422 ``data_validation_blocked`` when a ``block`` suite failed."""
    res = gate(db, ds, stage=stage, **kw)
    if res.blocked:
        first = res.blocked[0]
        suite = db.get(DataSuite, first.suite_id)
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "data_validation_blocked",
            f"The data of {ds.name[:80]} does not pass the validation suite "
            f"{(suite.name if suite else '')[:80]} ({first.failed} rule(s) failed), "
            f"so this {stage.replace('_', ' ')} was not started.",
            name=ds.name[:80],
            suite=(suite.name if suite else "")[:80],
            failed=first.failed,
            stage=stage,
            run_id=first.id,
        )
    return res


def hold_new_version(db: Session, ds: DataSource, snap: Dataset, *, stage: str, has_prior: bool) -> bool:
    """Gate a new version (ingest / refresh). ``True`` when it must be held back.

    The very first version has nothing to fall back to, so it is never held.
    """
    try:
        with db.begin_nested():
            res = gate(db, ds, stage=stage, snap=snap, user_id=snap.created_by, commit=False)
    except Exception:  # noqa: BLE001 - validation never fails a refresh
        return False
    return bool(res.blocked) and has_prior


def run_scheduled(job_id: str) -> None:
    """Scheduler tick of a ``data_validation`` job (target = the suite)."""
    from pycaret_server.db import ScheduledJob, get_session

    with get_session() as s:
        sched = s.get(ScheduledJob, job_id)
        if sched is None or not sched.enabled:
            return
        sched.last_run_at = datetime.now(UTC)
        suite = s.get(DataSuite, sched.target_id or "")
        ds = s.get(DataSource, suite.data_source_id) if suite is not None else None
        if suite is None or ds is None:
            sched.last_status, sched.last_error = "error", "suite_not_found"
            s.commit()
            return
        if daily_exhausted(s, suite.workspace_id) is not None:
            sched.last_status, sched.last_error = "skipped", "validation_daily_run_limit"
            s.commit()
            return
        run = evaluate_suite(s, suite, ds, stage="schedule", user_id=sched.created_by)
        sched.last_status = "error" if run.status == "error" else "ok"
        sched.last_error = run.error if run.status == "error" else None
        s.commit()


def version_stamp(db: Session, ds: DataSource) -> dict[str, Any] | None:
    """The version a run started now would train on (``None`` when it cannot be told)."""
    from pycaret_server import data_refresh

    snap = data_refresh.active_snapshot(db, ds)
    if snap is None:
        return None
    sha = (ds.config or {}).get("sha256")
    if ds.kind in data_refresh._UPLOAD_KINDS and sha and snap.content_hash and snap.content_hash != sha:  # noqa: SLF001
        return None
    return {"id": snap.id, "version": snap.version, "content_hash": snap.content_hash,
            "row_count": snap.row_count}
