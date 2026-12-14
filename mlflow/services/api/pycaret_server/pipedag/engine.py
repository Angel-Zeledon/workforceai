"""Run executor: turns a pipeline definition into step runs and drives them to the end.

``execute_run(run_id)`` is the whole algorithm and is **resumable**: every decision is
taken from the rows of the database (step statuses, outputs, handler state), never from
memory, so a run adopted after a restart, a run that waited for a person, and a rerun all
go through the same code. Within a call, ready steps run in parallel on a small thread
pool (bounded by the plan's ``max_pipeline_parallel``); the driver thread only decides and
persists. A process owns a run through ``owner`` + ``heartbeat_at`` (compare-and-set claim),
so two API replicas never drive one run; ``sweep()`` adopts runs whose owner stopped.

Timeouts are enforced at poll boundaries and when a handler returns (a blocking call is not
interrupted); handlers that wait (training, agent jobs, approvals) poll, so their timeout is
accurate to the poll interval.
"""

from __future__ import annotations

import json
import logging
import threading
import time
from concurrent.futures import Future, ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import delete, or_, select, update
from sqlalchemy.orm import Session

from pycaret_server.db import get_session
from pycaret_server.pipedag import expr as ex
from pycaret_server.pipedag import jobs
from pycaret_server.pipedag import steps as st
from pycaret_server.pipedag.models import (
    PipedagCache,
    PipedagPipeline,
    PipedagRun,
    PipedagStepRun,
)
from pycaret_server.scheduler_lock import PROCESS_ID

_log = logging.getLogger(__name__)

MAX_FOREACH = 100
MAX_OUTPUT_BYTES = 256 * 1024
TERMINAL_RUN = ("succeeded", "failed", "cancelled")
ACTIVE_RUN = ("queued", "running", "waiting")
DONE_OK = ("succeeded", "cached", "reused")
UNFINISHED = ("pending", "running", "waiting")
UPSTREAM_FAILED = "pipeline_upstream_failed"

_DRIVERS = ThreadPoolExecutor(max_workers=8, thread_name_prefix="pipedag-run")
_cancel_events: dict[str, threading.Event] = {}
_cancel_lock = threading.Lock()
_inline = False


def set_inline(flag: bool) -> None:
    """Run ``start_run`` synchronously (tests)."""
    global _inline
    _inline = flag


def _now() -> datetime:
    return datetime.now(UTC)


def _aware(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def cancel_event(run_id: str) -> threading.Event:
    with _cancel_lock:
        return _cancel_events.setdefault(run_id, threading.Event())


def _drop_cancel_event(run_id: str) -> None:
    with _cancel_lock:
        _cancel_events.pop(run_id, None)


def jsonable(value: Any, cap: int = MAX_OUTPUT_BYTES) -> Any:
    """``value`` as plain JSON (non-serialisable values become strings); too large -> a marker."""
    try:
        text = json.dumps(value, default=str)
    except (TypeError, ValueError):
        text = json.dumps(str(value))
    if len(text) > cap:
        return {"truncated": True, "bytes": len(text)}
    return json.loads(text)


# ------------------------------------------------------------------- start / claim


def start_run(run_id: str) -> None:
    """Hand a queued run to a driver thread (or run it inline in tests)."""
    if _inline:
        execute_run(run_id)
        return
    _DRIVERS.submit(_safe_execute, run_id)


def _safe_execute(run_id: str) -> None:
    try:
        execute_run(run_id)
    except Exception:  # noqa: BLE001 - the sweep adopts it again
        _log.exception("pipeline run %s crashed", run_id)


def _stale_seconds() -> int:
    from pycaret_server.config import get_settings

    return int(get_settings().pipedag_stale_run_seconds)


def _claim(run_id: str, owner: str) -> bool:
    now = _now()
    with get_session() as s:
        res = s.execute(
            update(PipedagRun)
            .where(
                PipedagRun.id == run_id,
                PipedagRun.status.in_(ACTIVE_RUN),
                or_(
                    PipedagRun.owner.is_(None),
                    PipedagRun.heartbeat_at.is_(None),
                    PipedagRun.heartbeat_at < now - timedelta(seconds=_stale_seconds()),
                ),
            )
            .values(owner=owner, heartbeat_at=now, status="running")
        )
        s.commit()
        if not res.rowcount:
            return False
        run = s.get(PipedagRun, run_id)
        if run is not None and run.started_at is None:
            run.started_at = now
            s.commit()
        return True


def _release(run_id: str, owner: str) -> None:
    with get_session() as s:
        s.execute(
            update(PipedagRun)
            .where(PipedagRun.id == run_id, PipedagRun.owner == owner)
            .values(owner=None)
        )
        s.commit()


def _parallel_for(workspace_id: str) -> int:
    from pycaret_server.billing import plans
    from pycaret_server.config import get_settings

    cap = int(get_settings().pipedag_max_parallel)
    with get_session() as s:
        try:
            _plan, limits = plans._workspace_limits(s, workspace_id)  # noqa: SLF001
        except Exception:  # noqa: BLE001
            limits = None
    plan_cap = getattr(limits, "max_pipeline_parallel", None) if limits is not None else None
    return max(1, min(cap, plan_cap) if plan_cap else cap)


# ------------------------------------------------------------------------ driver


def execute_run(run_id: str, *, owner: str = PROCESS_ID) -> str | None:
    """Drive ``run_id`` as far as it can go; returns its status afterwards (``None`` if not ours)."""
    if not _claim(run_id, owner):
        return None
    try:
        return _drive(run_id, owner)
    finally:
        _release(run_id, owner)


def _ensure_rows(run_id: str, spec: dict[str, Any]) -> None:
    with get_session() as s:
        have = {
            k for (k,) in s.execute(select(PipedagStepRun.key).where(PipedagStepRun.run_id == run_id))
        }
        for step in spec["steps"]:
            if step["id"] not in have:
                s.add(
                    PipedagStepRun(
                        run_id=run_id, step_id=step["id"], key=step["id"], type=step["type"], status="pending"
                    )
                )
        s.commit()


def _recover_running(run_id: str, spec: dict[str, Any]) -> None:
    """Rows left ``running`` by a driver that stopped: resume them (their handler state is saved)."""
    parents = {x["id"] for x in spec["steps"] if x["foreach"] is not None}
    with get_session() as s:
        for r in s.scalars(
            select(PipedagStepRun).where(PipedagStepRun.run_id == run_id, PipedagStepRun.status == "running")
        ):
            if r.key in parents:
                continue
            if (r.state or {}).get("handler"):
                r.status = "waiting"
                r.state = {**(r.state or {}), "next_poll_at": _now().isoformat()}
            else:
                r.status = "pending"
        s.commit()


def _snapshot_rows(run_id: str) -> dict[str, dict[str, Any]]:
    with get_session() as s:
        out: dict[str, dict[str, Any]] = {}
        for r in s.scalars(select(PipedagStepRun).where(PipedagStepRun.run_id == run_id)):
            out[r.key] = {
                "key": r.key,
                "step_id": r.step_id,
                "foreach_index": r.foreach_index,
                "status": r.status,
                "error_code": r.error_code,
                "output": r.output,
                "state": r.state or {},
                "started_at": r.started_at,
            }
        return out


def _set_row(run_id: str, key: str, **fields: Any) -> None:
    with get_session() as s:
        r = s.scalars(
            select(PipedagStepRun).where(PipedagStepRun.run_id == run_id, PipedagStepRun.key == key)
        ).first()
        if r is None:
            return
        for k, v in fields.items():
            setattr(r, k, v)
        s.commit()


def _env(run_id: str, run_params: dict[str, Any], rows: dict[str, dict[str, Any]]) -> dict[str, Any]:
    steps: dict[str, Any] = {}
    for key, r in rows.items():
        if r["foreach_index"] is not None or key != r["step_id"]:
            continue
        status = "succeeded" if r["status"] in DONE_OK else r["status"]
        steps[r["step_id"]] = {"status": status, "output": r["output"]}
    return {"params": run_params, "steps": steps, "run": {"id": run_id}}


def _is_blocking(row: dict[str, Any], step: dict[str, Any] | None) -> bool:
    if row["status"] == "cancelled":
        return True
    if row["status"] == "failed":
        return not (row["state"] or {}).get("continued")
    return row["status"] == "skipped" and row["error_code"] == UPSTREAM_FAILED


def _drive(run_id: str, owner: str) -> str:  # noqa: C901, PLR0912, PLR0915
    with get_session() as s:
        run = s.get(PipedagRun, run_id)
        if run is None:
            return "failed"
        spec, run_params, ws = run.spec, dict(run.params or {}), run.workspace_id
    steps = {s_["id"]: s_ for s_ in spec["steps"]}
    _ensure_rows(run_id, spec)
    _recover_running(run_id, spec)
    cancel = cancel_event(run_id)
    parallel = _parallel_for(ws)
    pool = ThreadPoolExecutor(max_workers=parallel, thread_name_prefix=f"pipedag-{run_id[:6]}")
    inflight: dict[str, Future] = {}
    wake = threading.Event()

    def submit(key: str) -> None:
        # The step itself runs as a job on the worker queue, not in this (API) process.
        fut = pool.submit(jobs.dispatch_and_wait, run_id, key, cancel)
        fut.add_done_callback(lambda _f: wake.set())
        inflight[key] = fut

    try:
        while True:
            now = _now()
            with get_session() as s:
                run = s.get(PipedagRun, run_id)
                if run is None:
                    return "failed"
                run.heartbeat_at = now
                run.owner = owner
                if run.cancel_requested:
                    cancel.set()
                s.commit()
            for k in [k for k, f in inflight.items() if f.done()]:
                f = inflight.pop(k)
                exc = f.exception()
                if exc is not None:  # _run_unit never raises; belt and braces
                    _log.error("step %s crashed: %r", k, exc)
                    _set_row(run_id, k, status="failed", error=f"{type(exc).__name__}: {exc}",
                             error_code="pipeline_step_failed", error_params={"detail": type(exc).__name__},
                             finished_at=_now())
            rows = _snapshot_rows(run_id)

            if cancel.is_set():
                _cancel_pending(run_id, rows, inflight)
                if not inflight:
                    return _finalize(run_id, "cancelled")
                wake.wait(0.2)
                wake.clear()
                continue

            env = _env(run_id, run_params, rows)
            progressed = False
            for step in spec["steps"]:
                sid = step["id"]
                base = rows[sid]
                if base["status"] == "running" and step["foreach"] is not None:
                    if _settle_foreach(run_id, step, rows):
                        progressed = True
                    continue
                if base["status"] != "pending":
                    continue
                need_rows = [rows[n] for n in step["needs"] if n in rows]
                if any(r["status"] in UNFINISHED for r in need_rows):
                    continue
                if any(_is_blocking(r, steps.get(r["step_id"])) for r in need_rows):
                    _set_row(run_id, sid, status="skipped", error_code=UPSTREAM_FAILED,
                             finished_at=_now(), logs="skipped: an upstream step did not succeed")
                    rows[sid]["status"] = "skipped"
                    rows[sid]["error_code"] = UPSTREAM_FAILED
                    progressed = True
                    continue
                try:
                    run_it = True
                    if step["when"] is not None:
                        run_it = bool(ex.evaluate(step["when"], env)) if isinstance(step["when"], str) else bool(step["when"])
                    items = None
                    if run_it and step["foreach"] is not None:
                        items = step["foreach"] if isinstance(step["foreach"], list) else ex.evaluate(step["foreach"], env)
                        if not isinstance(items, list):
                            raise ex.ExpressionError("foreach must produce a list")
                        if len(items) > MAX_FOREACH:
                            raise st.StepError("pipeline_foreach_too_large", "too many items", retryable=False, limit=MAX_FOREACH)
                except (ex.ExpressionError, st.StepError) as exc:
                    code = getattr(exc, "code", "pipeline_bad_expression")
                    _set_row(run_id, sid, status="failed", error=str(exc), error_code=code,
                             error_params=getattr(exc, "params", None) or {"detail": str(exc)},
                             finished_at=_now())
                    rows[sid]["status"] = "failed"
                    progressed = True
                    continue
                if not run_it:
                    _set_row(run_id, sid, status="skipped", finished_at=_now(), logs="skipped: when is false")
                    rows[sid]["status"] = "skipped"
                    progressed = True
                    continue
                if items is not None:
                    _expand_foreach(run_id, step, items)
                    rows = _snapshot_rows(run_id)
                    progressed = True
                    if not items:
                        continue
                    continue
                if len(inflight) < parallel:
                    _set_row(run_id, sid, status="running", started_at=_now())
                    rows[sid]["status"] = "running"
                    submit(sid)
                    progressed = True
            # instances of foreach steps, and released waiting steps that are due
            for key, r in list(rows.items()):
                if key in inflight or len(inflight) >= parallel:
                    continue
                step = steps.get(r["step_id"])
                if step is None:
                    continue
                if r["foreach_index"] is not None and r["status"] == "pending":
                    running = sum(
                        1 for k2, r2 in rows.items()
                        if r2["step_id"] == r["step_id"] and r2["foreach_index"] is not None
                        and (r2["status"] == "running" or k2 in inflight)
                    )
                    if running >= (step.get("max_parallel") or parallel):
                        continue
                    _set_row(run_id, key, status="running", started_at=_now())
                    rows[key]["status"] = "running"
                    submit(key)
                    progressed = True
                elif r["status"] == "waiting":
                    due = _aware(_parse(r["state"].get("next_poll_at")))
                    if due is None or due <= _now():
                        _set_row(run_id, key, status="running")
                        rows[key]["status"] = "running"
                        submit(key)
                        progressed = True
            rows = _snapshot_rows(run_id)
            if inflight:
                wake.wait(0.5)
                wake.clear()
                continue
            if progressed:
                continue
            statuses = [r["status"] for r in rows.values()]
            if any(x == "waiting" for x in statuses):
                _set_run(run_id, status="waiting")
                return "waiting"
            if all(x not in UNFINISHED for x in statuses):
                return _finalize(run_id, None)
            if any(x in ("pending", "running") for x in statuses):
                # nothing can move: a definition that validation should have refused
                for key, r in rows.items():
                    if r["status"] in ("pending", "running"):
                        _set_row(run_id, key, status="failed", error="the step could not be scheduled",
                                 error_code="pipeline_step_failed", error_params={"detail": "stuck"},
                                 finished_at=_now())
                continue
    finally:
        pool.shutdown(wait=False)


def _parse(text: Any) -> datetime | None:
    if not text:
        return None
    try:
        return datetime.fromisoformat(str(text))
    except ValueError:
        return None


def _set_run(run_id: str, **fields: Any) -> None:
    with get_session() as s:
        r = s.get(PipedagRun, run_id)
        if r is not None:
            for k, v in fields.items():
                setattr(r, k, v)
            s.commit()


def _cancel_pending(run_id: str, rows: dict[str, dict[str, Any]], inflight: dict[str, Future]) -> None:
    for key, r in rows.items():
        if key in inflight:
            continue
        if r["status"] == "waiting":
            _call_cancel(run_id, key)
        if r["status"] in ("pending", "waiting") or (r["status"] == "running" and key not in inflight):
            _set_row(run_id, key, status="cancelled", finished_at=_now())


def _call_cancel(run_id: str, key: str) -> None:
    """Ask the handler of a waiting step to stop what it started (training run, approval, job)."""
    with get_session() as s:
        run = s.get(PipedagRun, run_id)
        row = s.scalars(
            select(PipedagStepRun).where(PipedagStepRun.run_id == run_id, PipedagStepRun.key == key)
        ).first()
        if run is None or row is None:
            return
        entry = st.HANDLERS.get(row.type)
        if entry is None or entry.cancel is None:
            return
        ctx = st.StepContext(
            db=s, run_id=run_id, workspace_id=run.workspace_id, pipeline_id=run.pipeline_id,
            user_id=run.created_by, step_id=row.step_id, key=key, type=row.type, attempt=row.attempt,
            params={}, run_params={}, upstream={}, cancel_event=cancel_event(run_id),
            state=dict((row.state or {}).get("handler") or {}),
        )
        try:
            entry.cancel(ctx)
        except Exception:  # noqa: BLE001
            _log.debug("cancel hook of %s failed", key, exc_info=True)


def _expand_foreach(run_id: str, step: dict[str, Any], items: list[Any]) -> None:
    with get_session() as s:
        for i, item in enumerate(items):
            key = f"{step['id']}[{i}]"
            exists = s.scalars(
                select(PipedagStepRun).where(PipedagStepRun.run_id == run_id, PipedagStepRun.key == key)
            ).first()
            if exists is None:
                s.add(
                    PipedagStepRun(
                        run_id=run_id, step_id=step["id"], key=key, foreach_index=i, type=step["type"],
                        status="pending", state={"item": jsonable(item, 20_000)},
                    )
                )
        base = s.scalars(
            select(PipedagStepRun).where(PipedagStepRun.run_id == run_id, PipedagStepRun.key == step["id"])
        ).first()
        base.status = "running"
        base.started_at = base.started_at or _now()
        base.state = {"count": len(items)}
        s.commit()
    if not items:
        _set_row(run_id, step["id"], status="succeeded", output=[], finished_at=_now())


def _settle_foreach(run_id: str, step: dict[str, Any], rows: dict[str, dict[str, Any]]) -> bool:
    inst = [r for r in rows.values() if r["step_id"] == step["id"] and r["foreach_index"] is not None]
    if not inst or any(r["status"] in UNFINISHED for r in inst):
        return False
    inst.sort(key=lambda r: r["foreach_index"])
    failed = [r for r in inst if r["status"] == "failed" and not (r["state"] or {}).get("continued")]
    cancelled = [r for r in inst if r["status"] == "cancelled"]
    outputs = [r["output"] for r in inst]
    if failed or cancelled:
        first = failed[0] if failed else cancelled[0]
        with get_session() as s:
            src = s.scalars(
                select(PipedagStepRun).where(
                    PipedagStepRun.run_id == run_id, PipedagStepRun.key == first["key"]
                )
            ).first()
            err, code, params = (src.error, src.error_code, src.error_params) if src else (None, None, None)
        _set_row(run_id, step["id"], status="failed" if failed else "cancelled", output=outputs,
                 error=err, error_code=code, error_params=params, finished_at=_now(),
                 state={"continued": step["on_failure"] == "continue"} if failed else {})
    else:
        _set_row(run_id, step["id"], status="succeeded", output=outputs, finished_at=_now())
    return True


# ------------------------------------------------------------------ one step / unit


def _clip_logs(text: str, limit: int) -> str:
    return text if len(text) <= limit else "...(earlier lines dropped)\n" + text[-limit:]


def _run_unit(run_id: str, key: str, cancel: threading.Event) -> None:  # noqa: C901, PLR0912, PLR0915
    """Execute (or resume) one step instance; every outcome is persisted, nothing is raised."""
    from pycaret_server.config import get_settings

    log_limit = int(get_settings().pipedag_log_bytes)
    try:
        with get_session() as db:
            run = db.get(PipedagRun, run_id)
            row = db.scalars(
                select(PipedagStepRun).where(PipedagStepRun.run_id == run_id, PipedagStepRun.key == key)
            ).first()
            if run is None or row is None:
                return
            step = next(s for s in run.spec["steps"] if s["id"] == row.step_id)
            entry = st.HANDLERS.get(step["type"])
            rows = _snapshot_rows(run_id)
            env = _env(run_id, dict(run.params or {}), rows)
            if row.foreach_index is not None:
                env["item"] = (row.state or {}).get("item")
                env["index"] = row.foreach_index
            persisted = dict(row.state or {})
            handler_state: dict[str, Any] = dict(persisted.get("handler") or {})
            resumed = bool(handler_state) or row.attempt > 0
            logs_text = row.logs or ""
            started = _aware(row.started_at) or _now()
            if row.started_at is None:
                row.started_at = started
            try:
                params = ex.render(step["params"], env)
            except ex.ExpressionError as exc:
                _fail(db, row, st.StepError("pipeline_bad_expression", str(exc), retryable=False, detail=str(exc)), logs_text)
                return
            row.resolved_params = jsonable(params, 50_000)
            db.commit()
            if entry is None:
                _fail(db, row, st.StepError("pipeline_unknown_step_type", step["type"], retryable=False, type=step["type"]), logs_text)
                return
            upstream = {k: {"status": v["status"], "output": v["output"]} for k, v in env["steps"].items()}
            timeout = step.get("timeout_seconds")
            retry = step["retry"]
            attempt = max(1, row.attempt or 1)
            row.attempt = attempt
            db.commit()
            deadline_wall = started + timedelta(seconds=timeout) if timeout else None

            def mkctx(att: int) -> st.StepContext:
                rem = None
                if deadline_wall is not None:
                    rem = max(0.0, (deadline_wall - _now()).total_seconds())
                return st.StepContext(
                    db=db, run_id=run_id, workspace_id=run.workspace_id, pipeline_id=run.pipeline_id,
                    user_id=run.created_by, step_id=step["id"], key=key, type=step["type"], attempt=att,
                    params=params if isinstance(params, dict) else {}, run_params=dict(run.params or {}),
                    upstream=upstream, cancel_event=cancel,
                    deadline=(time.monotonic() + rem) if rem is not None else None,
                    state=handler_state, trigger_kind=run.trigger_kind,
                )

            ctx = mkctx(attempt)
            ckey = None
            if step["cache"].get("enabled") and not resumed:
                ckey = st.cache_key(ctx, params if isinstance(params, dict) else {})
                if ckey and _cache_hit(db, run, row, ckey, logs_text):
                    return
            elif step["cache"].get("enabled"):
                ckey = row.cache_key

            while True:
                if cancel.is_set():
                    _call_hook_cancel(entry, ctx)
                    row.status = "cancelled"
                    row.finished_at = _now()
                    row.state = {**persisted, "handler": handler_state}
                    row.logs = _clip_logs(logs_text, log_limit)
                    db.commit()
                    return
                if deadline_wall is not None and _now() >= deadline_wall:
                    _call_hook_cancel(entry, ctx)
                    err = st.StepError("pipeline_step_timeout", f"timed out after {timeout}s", retryable=False, step_id=step["id"], limit=timeout)
                    logs_text = _fail(db, row, err, logs_text, handler_state=handler_state, limit=log_limit)
                    return
                ctx.logs = []
                ctx.artifacts = []
                try:
                    out = entry.run(ctx)
                    err = None
                except st.StepError as exc:
                    out, err = None, exc
                except Exception as exc:  # noqa: BLE001 - every handler failure becomes a coded step error
                    out, err = None, _wrap(exc)
                if ctx.logs:
                    logs_text = _clip_logs(logs_text + ("\n" if logs_text else "") + "\n".join(ctx.logs), log_limit)
                arts = list(row.artifacts or [])
                for a in ctx.artifacts:
                    if a not in arts:
                        arts.append(a)
                row.artifacts = arts
                row.logs = logs_text
                if err is not None:
                    db.rollback()
                    row = db.scalars(
                        select(PipedagStepRun).where(PipedagStepRun.run_id == run_id, PipedagStepRun.key == key)
                    ).first()
                    if err.retryable and attempt < retry["max_attempts"] and not cancel.is_set():
                        wait_s = min(retry["backoff_seconds"] * (retry["backoff_factor"] ** (attempt - 1)), retry["max_backoff_seconds"])
                        logs_text = _clip_logs(
                            logs_text + f"\nattempt {attempt} failed ({err}); retrying in {wait_s}s", log_limit
                        )
                        attempt += 1
                        handler_state.clear()
                        row.attempt = attempt
                        row.logs = logs_text
                        row.artifacts = arts
                        row.error = str(err)[:2000]
                        row.state = {**persisted, "handler": {}}
                        db.commit()
                        ctx = mkctx(attempt)
                        cancel.wait(wait_s)
                        continue
                    logs_text = _fail(db, row, err, logs_text, handler_state=handler_state, limit=log_limit, arts=arts)
                    return
                if isinstance(out, st.Waiting):
                    row.state = {**persisted, "handler": handler_state,
                                 "next_poll_at": (_now() + timedelta(seconds=out.poll_seconds)).isoformat()}
                    if out.release:
                        row.status = "waiting"
                        db.commit()
                        return
                    db.commit()
                    cancel.wait(out.poll_seconds)
                    continue
                if deadline_wall is not None and _now() > deadline_wall + timedelta(seconds=1):
                    err = st.StepError("pipeline_step_timeout", f"timed out after {timeout}s", retryable=False, step_id=step["id"], limit=timeout)
                    _fail(db, row, err, logs_text, handler_state=handler_state, limit=log_limit, arts=arts)
                    return
                row.output = jsonable(out)
                row.status = "succeeded"
                row.finished_at = _now()
                row.error = None
                row.error_code = None
                row.state = {**persisted, "handler": handler_state}
                if ckey:
                    row.cache_key = ckey
                    _cache_store(db, run, step, row, ckey, arts)
                db.commit()
                return
    except Exception as exc:  # noqa: BLE001 - never leave a step 'running'
        _log.exception("step %s of run %s crashed", key, run_id)
        try:
            _set_row(run_id, key, status="failed", error=f"{type(exc).__name__}: {exc}"[:2000],
                     error_code="pipeline_step_failed", error_params={"detail": type(exc).__name__},
                     finished_at=_now())
        except Exception:  # noqa: BLE001
            _log.exception("could not record the crash of %s", key)


def _wrap(exc: Exception) -> st.StepError:
    code = getattr(exc, "code", None)
    params = getattr(exc, "params", None)
    if isinstance(code, str) and code and isinstance(params, dict):  # ApiError and engine errors
        message = str(getattr(exc, "detail", None) or exc)
        return st.StepError(code, message, retryable=getattr(exc, "status_code", 500) >= 500, **params)
    name = type(exc).__name__
    return st.StepError("pipeline_step_failed", f"{name}: {exc}", detail=f"{name}: {exc}"[:300])


def _call_hook_cancel(entry: st.HandlerEntry, ctx: st.StepContext) -> None:
    if entry.cancel is not None:
        try:
            entry.cancel(ctx)
        except Exception:  # noqa: BLE001
            _log.debug("cancel hook failed", exc_info=True)


def _fail(
    db: Session,
    row: PipedagStepRun,
    err: st.StepError,
    logs_text: str,
    *,
    handler_state: dict[str, Any] | None = None,
    limit: int = 262144,
    arts: list[Any] | None = None,
) -> str:
    step_state = dict(row.state or {})
    if handler_state is not None:
        step_state["handler"] = handler_state
    # ``on_failure: continue`` keeps the run going with this step marked failed.
    run = db.get(PipedagRun, row.run_id)
    step = next((s for s in (run.spec["steps"] if run else []) if s["id"] == row.step_id), None)
    if step is not None and step.get("on_failure") == "continue":
        step_state["continued"] = True
    row.status = "failed"
    row.error = str(err)[:2000]
    row.error_code = err.code
    row.error_params = jsonable({k: v for k, v in err.params.items()}, 5_000)
    row.finished_at = _now()
    row.state = step_state
    row.logs = _clip_logs(logs_text + ("\n" if logs_text else "") + f"ERROR {err.code}: {err}", limit)
    if arts is not None:
        row.artifacts = arts
    db.commit()
    return row.logs


# -------------------------------------------------------------------------- cache


def _cache_hit(db: Session, run: PipedagRun, row: PipedagStepRun, ckey: str, logs_text: str) -> bool:
    hit = db.scalars(
        select(PipedagCache).where(PipedagCache.workspace_id == run.workspace_id, PipedagCache.key == ckey)
    ).first()
    if hit is None:
        row.cache_key = ckey
        db.commit()
        return False
    exp = _aware(hit.expires_at)
    if exp is not None and exp <= _now():
        db.delete(hit)
        row.cache_key = ckey
        db.commit()
        return False
    hit.hits = (hit.hits or 0) + 1
    hit.last_hit_at = _now()
    row.status = "cached"
    row.cache_hit = True
    row.cache_key = ckey
    row.output = hit.output
    row.artifacts = hit.artifacts
    row.reused_from = hit.source_step_run_id
    row.finished_at = _now()
    row.logs = (logs_text + "\n" if logs_text else "") + f"cache hit (stored {hit.created_at.isoformat() if hit.created_at else ''})"
    db.commit()
    return True


def _cache_store(db: Session, run: PipedagRun, step: dict[str, Any], row: PipedagStepRun, ckey: str, arts: list[Any]) -> None:
    ttl = step["cache"].get("ttl_seconds")
    entry = db.scalars(
        select(PipedagCache).where(PipedagCache.workspace_id == run.workspace_id, PipedagCache.key == ckey)
    ).first()
    expires = _now() + timedelta(seconds=ttl) if ttl else None
    if entry is None:
        db.add(
            PipedagCache(
                workspace_id=run.workspace_id, pipeline_id=run.pipeline_id, key=ckey,
                step_type=step["type"], output=row.output, artifacts=arts, expires_at=expires,
                source_step_run_id=row.id,
            )
        )
    else:
        entry.output, entry.artifacts, entry.expires_at, entry.source_step_run_id = row.output, arts, expires, row.id


def clear_cache(workspace_id: str, pipeline_id: str | None = None) -> int:
    with get_session() as s:
        q = delete(PipedagCache).where(PipedagCache.workspace_id == workspace_id)
        if pipeline_id:
            q = q.where(PipedagCache.pipeline_id == pipeline_id)
        n = s.execute(q).rowcount or 0
        s.commit()
        return int(n)


# ---------------------------------------------------------------------- finalize


def _finalize(run_id: str, forced: str | None) -> str:
    with get_session() as s:
        run = s.get(PipedagRun, run_id)
        if run is None:
            return "failed"
        rows = list(s.scalars(select(PipedagStepRun).where(PipedagStepRun.run_id == run_id)))
        failed = [
            r for r in rows
            if r.status == "failed" and not (r.state or {}).get("continued") and r.foreach_index is None
        ]
        if forced:
            status = forced
        elif failed:
            status = "failed"
        elif any(r.status == "cancelled" for r in rows):
            status = "cancelled"
        else:
            status = "succeeded"
        run.status = status
        run.finished_at = _now()
        run.owner = None
        if failed:
            first = failed[0]
            run.error = first.error
            run.error_code = first.error_code
            run.error_params = {**(first.error_params or {}), "step_id": first.step_id}
        pipe = s.get(PipedagPipeline, run.pipeline_id)
        if pipe is not None:
            pipe.last_run_at = run.finished_at
            pipe.last_run_status = status
        payload = {
            "workspace_id": run.workspace_id,
            "pipeline_id": run.pipeline_id,
            "pipeline_name": pipe.name if pipe else None,
            "run_id": run.id,
            "status": status,
            "error": run.error,
            "trigger_kind": run.trigger_kind,
        }
        edges = _lineage_edges(run, rows)
        ws = run.workspace_id
        s.commit()
        try:
            from pycaret_server.pipedag import interfaces

            sink = interfaces.lineage_sink()
            for e in edges:
                sink.edge(s, ws, *e)
            s.commit()
        except Exception:  # noqa: BLE001 - lineage is decorative
            _log.debug("lineage of run %s failed", run_id, exc_info=True)
            s.rollback()
    _drop_cancel_event(run_id)
    try:
        from pycaret_server.webhooks import fire_event_async

        fire_event_async(f"pipeline_run.{status}", payload)
    except Exception:  # noqa: BLE001 - a webhook never breaks a run
        _log.debug("webhook of run %s failed", run_id, exc_info=True)
    return status


_EDGE_BY_ARTIFACT = {
    "data_source": ("in", "consumed"),
    "dataset": ("in", "consumed"),
    "run": ("out", "orchestrated"),
    "registered_model_version": ("out", "produced"),
    "deployment": ("out", "deployed"),
    "approval": ("out", "requested"),
}


def _lineage_edges(run: PipedagRun, rows: list[PipedagStepRun]) -> list[tuple[Any, ...]]:
    """``(source_kind, source_id, target_kind, target_id, relation, metadata)`` per artifact."""
    out: list[tuple[Any, ...]] = []
    seen: set[tuple[str, str]] = set()
    for r in rows:
        for a in r.artifacts or []:
            spec = _EDGE_BY_ARTIFACT.get(a.get("kind"))
            if spec is None or (a["kind"], a["id"]) in seen:
                continue
            seen.add((a["kind"], a["id"]))
            meta = {"step": r.step_id, "pipeline_id": run.pipeline_id, "version": run.version}
            if spec[0] == "in":
                out.append((a["kind"], a["id"], "pipeline_run", run.id, spec[1], meta))
            else:
                out.append(("pipeline_run", run.id, a["kind"], a["id"], spec[1], meta))
    return out


# ------------------------------------------------------------------ cancel / sweep


def request_cancel(run_id: str) -> bool:
    """Ask a run to stop; running steps are cancelled at their next poll."""
    with get_session() as s:
        run = s.get(PipedagRun, run_id)
        if run is None or run.status in TERMINAL_RUN:
            return False
        run.cancel_requested = True
        owner, status = run.owner, run.status
        s.commit()
    cancel_event(run_id).set()
    if status in ("queued", "waiting") or owner is None:
        start_run(run_id)  # no live driver: let one finish the cancellation
    return True


def sweep(limit: int = 20) -> int:
    """Adopt runs nobody drives (crashed owner, never started, waiting and due); prune the cache."""
    now = _now()
    started = 0
    with get_session() as s:
        stale = now - timedelta(seconds=_stale_seconds())
        candidates = list(
            s.scalars(
                select(PipedagRun)
                .where(PipedagRun.status.in_(ACTIVE_RUN))
                .order_by(PipedagRun.created_at)
                .limit(limit * 5)
            )
        )
        ids: list[str] = []
        for r in candidates:
            hb = _aware(r.heartbeat_at)
            created = _aware(r.created_at) or now
            if r.status == "waiting":
                due = s.scalars(
                    select(PipedagStepRun).where(
                        PipedagStepRun.run_id == r.id, PipedagStepRun.status == "waiting"
                    )
                ).all()
                if r.cancel_requested or any(
                    (_aware(_parse((w.state or {}).get("next_poll_at"))) or now) <= now for w in due
                ):
                    ids.append(r.id)
            elif r.owner is None and (now - created).total_seconds() > 30:
                ids.append(r.id)
            elif r.owner is not None and (hb is None or hb < stale):
                ids.append(r.id)
        s.execute(delete(PipedagCache).where(PipedagCache.expires_at.is_not(None), PipedagCache.expires_at < now))
        s.commit()
    for rid in ids[:limit]:
        start_run(rid)
        started += 1
    return started


SWEEP_JOB_ID = "system:pipedag-sweep"


def schedule_sweep() -> None:
    """Run :func:`sweep` every 20 seconds (safe on every replica: runs are claimed)."""
    from apscheduler.triggers.interval import IntervalTrigger

    from pycaret_server.scheduler import get_scheduler

    get_scheduler().add_job(
        _sweep_job, IntervalTrigger(seconds=20), id=SWEEP_JOB_ID,
        replace_existing=True, max_instances=1, coalesce=True,
    )


def _sweep_job() -> None:
    try:
        sweep()
    except Exception:  # noqa: BLE001 - the next tick retries
        _log.exception("pipeline sweep failed")
