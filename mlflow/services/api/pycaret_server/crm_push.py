"""Write a deployment's scored list back to a CRM or store, under the same rules as every other list.

A batch file or a scheduled list is checked in this order: the workspace opt-out list, the
deployment's action rule (yes/no), the stable control group, then the monitoring of the run. A
push to HubSpot, Shopify or WooCommerce goes through the very same code
(:func:`pycaret_server.pred_schedules.runner.score_and_shape`), then writes

* ``score_field``: the model's score (the rule's score, else the prediction), never for control rows;
* ``decision_field``: ``yes`` / ``no`` from the action rule, or ``control`` for the stable control
  group (nobody should be contacted on that value). Without a rule only control rows get it.
* ``reasons_field`` (optional): the adverse-action reasons of a ``no`` decision when the deployment
  has reason codes on (``CODE: text | CODE: text``, built from :func:`reasoncodes.service.flatten`
  columns); emptied for everyone else so an old reason never stays on a person.

People on the opt-out list are never written (and counted); anyone on it who was written before has both
fields emptied at the destination (``cleared``). A real push is a ``CrmPushRun`` run by a background job
in batches (:func:`run_job`) and its scored ids are kept with ``source = "crm"``, so real outcomes by id
measure it like any list.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

import pandas as pd
from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server.db import CrmPushRun, DataSource, Deployment
from pycaret_server.pred_schedules import runner

_log = logging.getLogger("pycaret.crmpush")

#: Value written instead of yes/no for the people held out as the control group.
CONTROL_MARKER = "control"
SOURCE = "crm"
JOB_KIND = "crm_push"
SAMPLE_ROWS = 10
#: People written per call to the destination; each call is retried on rate limits / server errors.
CHUNK = 100
RETRY_WAITS = (5.0, 15.0, 45.0)
#: People emptied at the destination per push (opted out after being written).
CLEAR_MAX = 5000
#: A push that shows no sign of life for this long is failed by the clean-up tick.
STUCK_AFTER = timedelta(minutes=30)
LIVE = ("queued", "running", "cancelling")


@dataclass
class PushSpec:
    id_column: str
    target: str
    id_property: str | None
    score_field: str
    decision_field: str
    control_pct: int = 0
    reasons_field: str | None = None


@dataclass
class Plan:
    counts: dict[str, int]
    people: list[dict[str, Any]]  # {"id", "score", "decision"}: what each person gets
    sample: list[dict[str, Any]]
    shaped: runner.Shaped
    opted_ids: list[str] = field(default_factory=list)  # ids of the people left out (opt-out)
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


def spec_of(run: CrmPushRun) -> PushSpec:
    f = run.fields or {}
    return PushSpec(
        id_column=run.id_column,
        target=run.target,
        id_property=f.get("id_property") or None,
        score_field=f["score"],
        decision_field=f["decision"],
        control_pct=int(run.control_pct or 0),
        reasons_field=f.get("reasons") or None,
    )


#: Longest reasons text written to one CRM field (most CRMs cap text properties near 64 KB;
#: a short line stays readable in a contact view).
REASONS_MAX = 1000


def reason_columns(db: Session, d: Deployment, scored: pd.DataFrame) -> list[tuple[str, str]] | None:
    """``[(code column, text column), ...]`` of the deployment's reason codes in ``scored``.

    The names are the ones :func:`reasoncodes.service.flatten` gives the batch files and scheduled
    lists; ``None`` when reason codes are off or the columns are not there.
    """
    from pycaret_server.reasoncodes import service as rc

    cfg = rc.active(db, d)
    if cfg is None:
        return None
    names = list(rc.flatten([], int(cfg["top_n"])))
    pairs = [(names[i], names[i + 1]) for i in range(0, len(names) - 1, 2)]
    if not pairs or any(c not in scored.columns or t not in scored.columns for c, t in pairs):
        return None
    return pairs


def reasons_text(row: Any, pairs: list[tuple[str, str]]) -> str:
    parts = []
    for code_col, text_col in pairs:
        code = str(row[code_col] or "").strip()
        if code:
            text = str(row[text_col] or "").strip()
            parts.append(f"{code}: {text}" if text else code)
    return " | ".join(parts)[:REASONS_MAX]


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

    ``dry`` reads the source as it is; a real plan refreshes it first. Neither writes the opt-out
    audit row (the job does, once it starts). Raises ``RunError`` like a scheduled run (missing
    column, no identity column, ...).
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
        audit=False,
        extra_identity=(spec.id_column,) if spec.id_property == "email" else (),
        keep_suppressed_column=spec.id_column,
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
    pairs = reason_columns(db, d, scored) if spec.reasons_field else None
    counts = {"no_id": 0, "duplicate_id": 0, "no_score": 0, "control": 0}
    people: list[dict[str, Any]] = []
    seen: set[str] = set()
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
        person: dict[str, Any] = {"id": rid, "score": score, "decision": decision}
        if spec.reasons_field:
            person["reasons"] = reasons_text(scored.loc[idx], pairs) if pairs and decision == "no" else ""
        people.append(person)
    plan_counts = {
        "rows_read": int(shaped.rows_in + shaped.suppressed),
        "opted_out": int(shaped.suppressed),
        "control": counts["control"],
        "skipped": counts["no_id"] + counts["duplicate_id"] + counts["no_score"],
        "skipped_no_id": counts["no_id"],
        "skipped_duplicate_id": counts["duplicate_id"],
        "skipped_no_score": counts["no_score"],
        "to_write": len(people),
    }
    plan = Plan(
        counts=plan_counts,
        people=people,
        sample=people[:SAMPLE_ROWS],
        shaped=shaped,
        opted_ids=[i for i in (_text_id(v) for v in shaped.suppressed_ids or []) if i],
        warnings=list(shaped.warnings),
        has_rule=rule_cols is not None,
    )
    if rule_cols is None:
        plan.warnings.append("no_action_rule")
    if spec.reasons_field and pairs is None:
        plan.warnings.append("no_reason_codes")
    suggested = action_monitor.default_control_pct(db, d)
    if not spec.control_pct and suggested:
        plan.warnings.append("control_group_suggested")
    if not spec.control_pct and _used_control_before(db, d):
        plan.warnings.append("control_group_used_before")
    return plan


def _used_control_before(db: Session, d: Deployment) -> bool:
    from pycaret_server.db import ScoredRow

    return (
        db.scalar(
            select(ScoredRow.id)
            .where(ScoredRow.deployment_id == d.id, ScoredRow.control.is_(True))
            .limit(1)
        )
        is not None
    )


# ------------------------------------------------------------------ the background job


def _push_retrying(driver: Any, **kwargs: Any) -> Any:
    """``driver.push`` again after a rate limit or a server error (waits 5, 15, 45 s); a refused
    key (401 / 403) stops at once."""
    from pycaret_server.datasources import store_common
    from pycaret_server.datasources.store_common import StoreApiError

    for attempt in range(len(RETRY_WAITS) + 1):
        try:
            return driver.push(**kwargs)
        except StoreApiError as exc:
            retriable = exc.status is None or exc.status == 429 or exc.status >= 500
            if not retriable or attempt == len(RETRY_WAITS):
                raise
            store_common._sleep(RETRY_WAITS[attempt])
    raise AssertionError("unreachable")  # pragma: no cover


def _beat() -> str:
    return datetime.now(UTC).isoformat()


def _fail(db: Session, run: CrmPushRun, code: str, message: str) -> None:
    run.status = "failed"
    run.error_code = code
    run.errors = [*(run.errors or []), {"error": message[:300]}][:20]
    run.finished_at = datetime.now(UTC)
    db.commit()


def _written_before(db: Session, workspace_id: str, ids: list[str]) -> set[str]:
    """Of ``ids``, those a push of this workspace already wrote (clear or hashed in the log)."""
    from pycaret_server import action_monitor
    from pycaret_server.db import ScoredRow

    forms = {i: action_monitor.id_forms(i) for i in ids}
    wanted = sorted({f for pair in forms.values() for f in pair})
    found: set[str] = set()
    for start in range(0, len(wanted), 500):
        found.update(
            db.scalars(
                select(ScoredRow.business_id)
                .where(
                    ScoredRow.workspace_id == workspace_id,
                    ScoredRow.source == SOURCE,
                    ScoredRow.business_id.in_(wanted[start : start + 500]),
                )
                .distinct()
            )
        )
    return {i for i, (clear, hashed) in forms.items() if clear in found or hashed in found}


def _to_clear(db: Session, workspace_id: str, plan: Plan) -> list[str]:
    """People who opted out and were written before: those in this list and any id a past push kept."""
    from pycaret_server.compliance import suppression
    from pycaret_server.db import ScoredRow

    todo: dict[str, None] = dict.fromkeys(_written_before(db, workspace_id, plan.opted_ids))
    listed = suppression.hashes(db, workspace_id)
    if listed:
        for bid in db.scalars(
            select(ScoredRow.business_id)
            .where(
                ScoredRow.workspace_id == workspace_id,
                ScoredRow.source == SOURCE,
                ~ScoredRow.business_id.like("h:%"),
            )
            .distinct()
            .limit(200_000)
        ):
            if len(todo) >= CLEAR_MAX:
                break
            h = suppression.hash_key(workspace_id, bid)
            if h is not None and h in listed:
                todo[bid] = None
    return list(todo)[:CLEAR_MAX]


def _fields(spec: PushSpec) -> list[tuple[str, str]]:
    """``(destination field, plan key)`` of every field a push writes."""
    out = [(spec.decision_field, "decision"), (spec.score_field, "score")]
    if spec.reasons_field:
        out.append((spec.reasons_field, "reasons"))
    return out


def _clear_opted_out(
    db: Session, d: Deployment, plan: Plan, *, driver: Any, config: dict[str, Any], secret: str | None, spec: PushSpec
) -> tuple[int, int]:
    """Empty the fields of the people on the opt-out list who were written before.

    Returns ``(cleared, failed)``. Safe to repeat: every push does it again.
    """
    ids = _to_clear(db, d.workspace_id, plan)
    failed: set[str] = set()
    for start in range(0, len(ids), CHUNK):
        recs = [{"id": i, "value": ""} for i in ids[start : start + CHUNK]]
        for field_name, _key in _fields(spec):
            res = _push_retrying(
                driver,
                config=config,
                secret_value=secret,
                table=spec.target,
                field_name=field_name,
                records=recs,
                id_property=spec.id_property,
                clear=True,
            )
            failed.update(res.failed_ids)
    return len(ids) - len(failed), len(failed)


def _record_monitoring(
    db: Session, d: Deployment, plan: Plan, run: CrmPushRun, spec: PushSpec, written: set[str]
) -> None:
    """Run log, drift check and scored ids of the people really written (never fails the run)."""
    from pycaret_server import action_monitor

    mon = plan.shaped.monitor or {}
    scored: pd.DataFrame = mon["scored"]
    model_input: pd.DataFrame = mon["model_input"]
    control = mon["control"]
    keep = scored[spec.id_column].map(_text_id).isin(written)
    if not bool(keep.all()):
        if len(model_input) == len(keep):
            model_input = model_input.loc[keep.to_numpy()]
        scored = scored[keep]
        control = control.loc[scored.index] if control is not None else None
    if scored.empty:
        return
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
) -> None:
    """Write the plan in batches of :data:`CHUNK` people, then empty the opted-out ones.

    Progress is saved after every batch. A refused key or a service that keeps failing stops the
    run as ``failed`` with what was done so far (``written`` counts only finished batches; the
    interrupted batch is reported as ``unsure``).
    """
    from pycaret_server.datasources.store_common import StoreApiError
    from pycaret_server.pred_schedules.errors import RunError

    people = plan.people
    total = len(people)
    failed: set[str] = set()
    skipped: set[str] = set()  # the destination refused them on purpose (unsubscribed ...)
    errors: list[dict[str, str]] = []
    done = 0
    stop: StoreApiError | None = None
    unsure = 0
    run.status = "running"
    halt: str | None = None
    for start in range(0, total, CHUNK):
        db.refresh(run)  # cancelled by the user (or failed by the clean-up) from another session?
        if run.status in ("cancelling", "cancelled", "failed"):
            halt = run.status
            break
        chunk = people[start : start + CHUNK]
        try:
            for field_name, key in _fields(spec):
                recs = [{"id": p["id"], "value": p.get(key)} for p in chunk if p.get(key) is not None]
                if not recs:
                    continue
                res = _push_retrying(
                    driver,
                    config=config,
                    secret_value=secret,
                    table=spec.target,
                    field_name=field_name,
                    records=recs,
                    id_property=spec.id_property,
                )
                failed.update(res.failed_ids)
                skipped.update(getattr(res, "skipped_ids", ()))
                errors.extend({**e, "field": field_name} for e in res.errors)
        except StoreApiError as exc:
            stop, unsure = exc, len(chunk)
            break
        done = start + len(chunk)
        run.counts = {
            **plan.counts,
            "written": done - len(failed | skipped),
            "failed": len(failed),
            "progress": {"done": done, "total": total},
            "heartbeat": _beat(),
        }
        run.errors = errors[:20]
        db.commit()
    written_ids = {p["id"] for p in people[:done]} - failed - skipped
    cleared = clear_failed = 0
    if stop is None and halt is None:
        try:
            cleared, clear_failed = _clear_opted_out(
                db, d, plan, driver=driver, config=config, secret=secret, spec=spec
            )
        except StoreApiError as exc:
            stop = exc
    counts = {
        **plan.counts,
        "written": len(written_ids),
        "failed": len(failed),
        "suppressed_at_destination": len(skipped),
        "cleared": cleared,
        "clear_failed": clear_failed,
        "progress": {"done": done, "total": total},
        "heartbeat": _beat(),
    }
    if unsure:
        counts["unsure"] = unsure
    run.counts = counts
    run.errors = errors[:20]
    run.finished_at = datetime.now(UTC)
    if halt == "failed":
        pass  # the clean-up tick already failed it and wrote why
    elif halt is not None:
        run.status = "cancelled"
    elif stop is not None:
        run.status = "failed"
        # The same coded error every other run failure uses (``crm_push_failed`` in errors.json).
        run.error_code = RunError(str(stop), code="crm_push_failed").code
        run.errors = [*errors[:19], {"error": str(stop)[:300]}]
    else:
        run.status = "succeeded" if not failed and not clear_failed else "partial"
    db.commit()
    _record_monitoring(db, d, plan, run, spec, written_ids)


def run_job(run_id: str) -> tuple[str, str | None]:
    """Run one queued push end to end (worker or in-process). Never raises; ``(status, error)``."""
    from pycaret_server.api.connections import _resolve_secret, strip_server_only_keys
    from pycaret_server.compliance import suppression
    from pycaret_server.datasources import get_driver
    from pycaret_server.db import Connection, get_session
    from pycaret_server.pred_schedules.errors import RunError

    db = get_session()
    try:
        run = db.get(CrmPushRun, run_id)
        if run is None:
            return "failed", "run not found"
        if run.status == "cancelled":
            return "cancelled", None  # cancelled while it was waiting in the queue
        run.status = "running"
        db.commit()
        try:
            d = db.get(Deployment, run.deployment_id)
            ds = db.get(DataSource, run.data_source_id) if run.data_source_id else None
            c = db.get(Connection, run.connection_id) if run.connection_id else None
            if d is None or ds is None or c is None or c.workspace_id != run.workspace_id:
                raise RunError(
                    "the deployment, data source or connection is gone", code="crm_push_source_gone"
                )
            spec = spec_of(run)
            plan = build_plan(db, d, ds, run.created_by, spec, dry=False)
            if plan.to_write > int((run.fields or {}).get("confirmed") or 0):
                # Never write more people than the user confirmed (fewer is fine).
                raise RunError(
                    "the list grew since it was confirmed",
                    code="crm_push_counts_changed",
                    to_write=plan.to_write,
                    confirmed=int((run.fields or {}).get("confirmed") or 0),
                )
            if plan.counts["opted_out"]:
                suppression.record(d.workspace_id, SOURCE, plan.counts["opted_out"])
            run.counts = {
                **plan.counts,
                "progress": {"done": 0, "total": plan.to_write},
                "heartbeat": _beat(),
            }
            db.commit()
            execute(
                db,
                d,
                plan,
                driver=get_driver(c.kind),
                config=strip_server_only_keys(c.config),
                secret=_resolve_secret(db, c),
                spec=spec,
                run=run,
            )
        except RunError as exc:
            db.rollback()
            _fail(db, run, exc.code or "crm_push_failed", str(exc))
        except Exception as exc:  # noqa: BLE001 - the run row says what happened
            db.rollback()
            _log.exception("crm push %s crashed", run_id)
            crash = RunError(f"{type(exc).__name__}: {exc}", code="crm_push_failed")
            _fail(db, run, crash.code or "crm_push_failed", str(crash))
        return run.status, run.errors[-1]["error"] if run.status == "failed" and run.errors else None
    finally:
        db.close()


# ------------------------------------------------------------- cancelling and stuck runs


def request_cancel(db: Session, run: CrmPushRun) -> str | None:
    """Cancel ``run``: at once while queued, after the current batch while running.

    Returns the new status, or ``None`` when it is already over (nothing to cancel). Commits.
    """
    if run.status == "queued":
        run.status, run.finished_at = "cancelled", datetime.now(UTC)
    elif run.status in ("running", "cancelling"):
        run.status = "cancelling"
    else:
        return None
    db.commit()
    return run.status


def _last_sign_of_life(run: CrmPushRun) -> datetime:
    beat = (run.counts or {}).get("heartbeat")
    try:
        when = datetime.fromisoformat(beat) if beat else None
    except (TypeError, ValueError):
        when = None
    when = when or run.created_at
    return when if when.tzinfo is not None else when.replace(tzinfo=UTC)


def reap_stuck(now: datetime | None = None) -> int:
    """Fail pushes that are waiting or running with no progress for :data:`STUCK_AFTER`.

    Called by the prediction clean-up tick (``pred_schedules.jobs.run_purge``). A worker that
    died mid-push leaves the run in ``running`` for ever otherwise.
    """
    from pycaret_server.db import get_session
    from pycaret_server.pred_schedules.errors import RunError

    now = now or datetime.now(UTC)
    n = 0
    with get_session() as db:
        for run in db.scalars(select(CrmPushRun).where(CrmPushRun.status.in_(LIVE))).all():
            if now - _last_sign_of_life(run) <= STUCK_AFTER:
                continue
            err = RunError("the push stopped making progress", code="crm_push_stuck")
            _fail(db, run, err.code, str(err))
            n += 1
    return n


# ----------------------------------------------------------------------- queueing


def queue(db: Session, run: CrmPushRun) -> None:
    """Create the ``crm_push`` job of ``run`` (committed) and hand it to the worker."""
    from pycaret_server.db import Job

    job = Job(kind=JOB_KIND, status="queued", payload={"crm_push_run_id": run.id}, max_attempts=1)
    db.add(job)
    db.flush()
    run.job_id = job.id
    db.commit()
    submit(run.id, job.id)


_executor: Any = None


def _get_executor() -> Any:
    global _executor
    if _executor is None:
        from concurrent.futures import ThreadPoolExecutor

        _executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="pyc-crmpush")
    return _executor


def _run_inprocess(run_id: str, job_id: str | None) -> None:
    from pycaret_server.db import Job, get_session

    session = get_session()
    try:
        job = session.get(Job, job_id) if job_id else None
        if job is not None:
            job.status, job.started_at = "running", datetime.now(UTC)
            job.attempts += 1
            session.commit()
        status, error = run_job(run_id)
        if job is not None:
            job.status = "failed" if status == "failed" else "succeeded"
            job.error = error if status == "failed" else None
            job.finished_at = datetime.now(UTC)
            session.commit()
    finally:
        session.close()


def submit(run_id: str, job_id: str | None) -> None:
    """Redis queue when configured, else the in-process executor (same pattern as scheduled runs)."""
    from pycaret_server.config import get_settings

    settings = get_settings()
    if settings.runs_backend == "redis" and job_id:
        try:
            from pycaret_server.runs.queue_redis import enqueue_job

            enqueue_job(job_id, queue="default", redis_url=settings.redis_url)
            return
        except Exception:  # noqa: BLE001
            _log.warning("redis backend selected but enqueue failed; running in-process")
    _get_executor().submit(_run_inprocess, run_id, job_id)


def handle_job(job: Any, session: Session) -> None:
    """Worker handler for ``kind="crm_push"``."""
    run_id = (job.payload or {}).get("crm_push_run_id")
    run = session.get(CrmPushRun, run_id) if run_id else None
    if run is None or run.job_id != job.id:
        raise ValueError("job payload does not match its crm push run")
    status, error = run_job(run_id)
    if status == "failed":
        raise RuntimeError(error or "crm push failed")
