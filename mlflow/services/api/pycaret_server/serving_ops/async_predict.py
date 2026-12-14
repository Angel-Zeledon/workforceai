"""Asynchronous inference: queue a long prediction, poll it or get a signed callback.

``POST /deployments/{slug}/predict-async`` stores the request and a ``Job`` of kind
``async_predict`` (Redis worker, or the in-process executor as fallback). The job scores
the rows with the deployment's champion (in-process or its serving runtime), logs the call
like an online one (``source = "async"``), keeps the answer for
``async_predict_ttl_hours`` and POSTs it to ``callback_url`` when one was given:

    X-Mymlflow-Signature: sha256=<hex HMAC-SHA256 of the raw body, key = callback_secret>
    X-Mymlflow-Event: async_prediction.finished

The callback goes through the egress guard (public destinations only, no redirects).
The input rows are dropped once the request is answered.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import secrets
import uuid
from concurrent.futures import Future, ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from pycaret_server.config import get_settings
from pycaret_server.crypto import decrypt, encrypt
from pycaret_server.db import Deployment, Job, Pipeline, get_session
from pycaret_server.errors import coded_params
from pycaret_server.serving_ops.models import AsyncPrediction

_log = logging.getLogger("pycaret.serving_ops.async")

JOB_KIND = "async_predict"
PENDING = ("queued", "running")

_executor: ThreadPoolExecutor | None = None


def _now() -> datetime:
    return datetime.now(UTC)


def _iso(dt: datetime | None) -> str | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return dt.isoformat()


def pending_count(db: Session, workspace_id: str) -> int:
    return int(
        db.scalar(
            select(func.count())
            .select_from(AsyncPrediction)
            .where(AsyncPrediction.workspace_id == workspace_id, AsyncPrediction.status.in_(PENDING))
        )
        or 0
    )


def serialise(a: AsyncPrediction, *, with_result: bool = True) -> dict[str, Any]:
    out: dict[str, Any] = {
        "id": a.id,
        "deployment_id": a.deployment_id,
        "status": a.status,
        "n_rows": a.n_rows,
        "created_at": _iso(a.created_at),
        "started_at": _iso(a.started_at),
        "finished_at": _iso(a.finished_at),
        "expires_at": _iso(a.expires_at),
        "callback_url": a.callback_url,
        "callback_status": a.callback_status,
        "error": {"code": a.error_code, "message": a.error} if a.status == "failed" else None,
    }
    if with_result:
        out["result"] = a.result if a.status == "succeeded" else None
    return out


def create(
    db: Session,
    d: Deployment,
    rows: list[dict],
    *,
    callback_url: str | None,
    user_id: str | None,
) -> tuple[AsyncPrediction, str | None]:
    """Store the request and its job; returns ``(row, callback_secret or None)``."""
    secret = secrets.token_urlsafe(32) if callback_url else None
    job = Job(
        kind=JOB_KIND,
        status="queued",
        payload={"deployment_id": d.id},
        max_attempts=1,
    )
    db.add(job)
    db.flush()
    a = AsyncPrediction(
        deployment_id=d.id,
        workspace_id=d.workspace_id,
        status="queued",
        rows=rows,
        n_rows=len(rows),
        callback_url=callback_url,
        callback_secret=encrypt(secret) if secret else None,
        job_id=job.id,
        created_by=user_id,
        expires_at=_now() + timedelta(hours=get_settings().async_predict_ttl_hours),
    )
    db.add(a)
    db.flush()
    job.payload = {"deployment_id": d.id, "async_prediction_id": a.id}
    db.commit()
    db.refresh(a)
    return a, secret


def _get_executor() -> ThreadPoolExecutor:
    global _executor
    if _executor is None:
        _executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="pyc-async")
    return _executor


def submit(async_id: str, job_id: str | None) -> Future | None:
    """Hand the request to the Redis queue, or the in-process executor as fallback."""
    settings = get_settings()
    if settings.runs_backend == "redis" and job_id:
        try:
            from pycaret_server.runs.queue_redis import enqueue_job

            enqueue_job(job_id, queue="default", redis_url=settings.redis_url)
            return None
        except Exception:  # noqa: BLE001
            _log.warning("redis backend selected but enqueue failed; running in-process")
    return _get_executor().submit(_run_inprocess, async_id, job_id)


def _run_inprocess(async_id: str, job_id: str | None) -> None:
    session = get_session()
    try:
        job = session.get(Job, job_id) if job_id else None
        if job is not None:
            job.status = "running"
            job.started_at = _now()
            job.attempts += 1
            session.commit()
        status_ = execute(async_id)
        if job is not None:
            job.status = "succeeded" if status_ == "succeeded" else "failed"
            job.finished_at = _now()
            session.commit()
    except Exception:  # noqa: BLE001 - execute records its own failures
        _log.exception("async prediction %s crashed", async_id)
    finally:
        session.close()


def handle_job(job: Job, session: Session) -> None:
    """Worker handler for ``kind="async_predict"``."""
    aid = (job.payload or {}).get("async_prediction_id")
    a = session.get(AsyncPrediction, aid) if aid else None
    if a is None or a.job_id != job.id:
        raise ValueError("job payload does not match its async prediction")
    status_ = execute(a.id)
    if status_ != "succeeded":
        raise RuntimeError(f"async prediction {a.id} {status_}")


def execute(async_id: str) -> str:
    """Score one queued request; returns its final status (never raises)."""
    from pycaret_server.serving_ops import gateway
    from pycaret_server.serving_ops.records import log_prediction

    db = get_session()
    try:
        claimed = db.execute(
            update(AsyncPrediction)
            .where(AsyncPrediction.id == async_id, AsyncPrediction.status == "queued")
            .values(status="running", started_at=_now())
        ).rowcount
        db.commit()
        a = db.get(AsyncPrediction, async_id)
        if a is None:
            return "missing"
        if not claimed:
            return a.status
        d = db.get(Deployment, a.deployment_id)
        rows = list(a.rows or [])
        request_id = str(uuid.uuid4())
        try:
            if d is None or d.status != "active" or not d.pipeline_id:
                raise _Failure("deployment_not_serving", "the deployment is not serving any more")
            pipe = db.get(Pipeline, d.pipeline_id)
            if pipe is None:
                raise _Failure("deployment_not_serving", "the deployment is not serving any more")
            target = gateway.resolve(db, d)
            preds, latency, ignored = target.predict(d.endpoint_slug, pipe.stored_path, rows)
        except Exception as exc:  # noqa: BLE001 - recorded on the row
            code, _params = coded_params(exc)
            if isinstance(exc, _Failure):
                code = exc.code
            a.status = "failed"
            a.error_code = (code or "prediction_failed")[:80]
            a.error = str(getattr(exc, "detail", None) or exc)[:2000]
            if d is not None:
                log_prediction(
                    db,
                    d,
                    request_id=request_id,
                    rows=rows,
                    preds=None,
                    latency_ms=None,
                    error=f"{type(exc).__name__}: {exc}",
                    source="async",
                    user_id=a.created_by,
                    meta={"async_prediction_id": a.id},
                )
        else:
            from pycaret_server.api.deployments import apply_decision_rule
            from pycaret_server.model_identity import deployment_model_block

            rule = apply_decision_rule(d, preds)
            a.status = "succeeded"
            a.result = {
                "request_id": request_id,
                "predictions": preds,
                "latency_ms": latency,
                "ignored_columns": ignored,
                "model": deployment_model_block(db, d),
                **({"decision_rule": rule} if rule else {}),
            }
            log_prediction(
                db,
                d,
                request_id=request_id,
                rows=rows,
                preds=preds,
                latency_ms=latency,
                source="async",
                user_id=a.created_by,
                meta={"async_prediction_id": a.id},
            )
        a.finished_at = _now()
        a.rows = None
        db.commit()
        if a.callback_url:
            deliver_callback(db, a)
        _fire_finished(a)
        return a.status
    finally:
        db.close()


class _Failure(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def signature(secret: str, body: bytes) -> str:
    return "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


def deliver_callback(db: Session, a: AsyncPrediction) -> None:
    """POST the finished request to its callback URL (best effort, one try + one retry)."""
    from pycaret_server.security.egress import guarded_http_client

    secret = decrypt(a.callback_secret) if a.callback_secret else ""
    body = json.dumps(serialise(a), default=str, separators=(",", ":")).encode()
    headers = {
        "Content-Type": "application/json",
        "X-Mymlflow-Event": "async_prediction.finished",
        "X-Mymlflow-Delivery": str(uuid.uuid4()),
        "X-Mymlflow-Signature": signature(secret, body),
    }
    ok = False
    for _attempt in range(2):
        try:
            with guarded_http_client(timeout=10.0, follow_redirects=False) as client:
                r = client.post(a.callback_url, content=body, headers=headers)
            if 200 <= r.status_code < 300:
                ok = True
                break
            if r.status_code < 500 and r.status_code != 429:
                break
        except Exception:  # noqa: BLE001 - recorded as failed
            _log.info("callback of async prediction %s failed", a.id, exc_info=True)
    a.callback_status = "delivered" if ok else "failed"
    db.commit()


def _fire_finished(a: AsyncPrediction) -> None:
    try:
        from pycaret_server.webhooks import fire_event_async

        fire_event_async(
            "async_prediction.finished",
            {
                "workspace_id": a.workspace_id,
                "deployment_id": a.deployment_id,
                "async_prediction_id": a.id,
                "status": a.status,
                "n_rows": a.n_rows,
            },
        )
    except Exception:  # noqa: BLE001
        _log.warning("async_prediction.finished webhook failed", exc_info=True)


def expire(db: Session) -> int:
    """Forget answers past their time (serving tick). Returns how many rows expired."""
    now = _now()
    rows = db.scalars(
        select(AsyncPrediction).where(
            AsyncPrediction.expires_at < now, AsyncPrediction.status != "expired"
        ).limit(1000)
    ).all()
    for a in rows:
        a.status = "expired"
        a.result = None
        a.rows = None
    if rows:
        db.commit()
    return len(rows)


def requeue_stale(db: Session, *, older_than_seconds: int = 300) -> int:
    """In-process backend: hand queued requests to the executor again (API restarted).

    ``execute`` claims a request atomically, so a request that is in fact still waiting
    in the executor is never scored twice.
    """
    if get_settings().runs_backend == "redis":
        return 0
    cutoff = _now() - timedelta(seconds=older_than_seconds)
    rows = db.execute(
        select(AsyncPrediction.id, AsyncPrediction.job_id)
        .where(AsyncPrediction.status == "queued", AsyncPrediction.created_at < cutoff)
        .limit(100)
    ).all()
    for aid, job_id in rows:
        submit(aid, job_id)
    return len(rows)
