"""Champion / challenger serving for a deployment.

A deployment answers with its *champion*. Besides it, it can hold challengers:

- ``shadow``: a copy of every request is scored off the request path by a
  small worker pool. The answer is logged, never returned, and a full queue
  drops the copy (counted) instead of slowing the caller down.
- ``split``: ``split_percent`` of the traffic is answered by the challenger.
  The share is sticky by an optional request key (the same key always meets
  the same model); without a key each request is drawn at random.
- ``paused``: kept for comparison or rollback, receives nothing. A champion
  that was replaced by a promotion lives on as a paused ``former_champion``.

Everything here is best effort towards the *customer*: a challenger that
fails never fails or delays a champion answer.
"""

from __future__ import annotations

import hashlib
import logging
import queue
import random
import threading
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import status
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from pycaret_server.billing import plans
from pycaret_server.config import get_settings
from pycaret_server.db import (
    ChallengerLog,
    Deployment,
    DeploymentChallenger,
    Pipeline,
    PredictionLog,
    RegisteredModel,
    RegisteredModelVersion,
    Trial,
)
from pycaret_server.errors import ApiError
from pycaret_server.model_identity import model_block
from pycaret_server.serving import get_registry, pipeline_input_columns

_log = logging.getLogger("pycaret.challengers")

MODES = ("shadow", "split", "paused")
#: Predictions kept per logged request.
MAX_LOGGED_PREDICTIONS = 50
#: Rows read per model when comparing (newest first).
MAX_COMPARED_LOGS = 5000
#: Rows with an actual a model needs before its accuracy is called meaningful.
MIN_ACTUALS = 30
#: A challenger counts as better (or worse) only when it differs from the
#: champion, on the same requests, by more than this share of the champion's
#: value; smaller gaps are noise ("no clear difference").
VERDICT_MARGIN = 0.01


def challenger_key(slug: str, challenger_id: str) -> str:
    """Registry key under which a challenger's pipeline is cached."""
    return f"{slug}#ch:{challenger_id}"


# ------------------------------------------------------------------ routing

_rng = random.Random()
_rng_lock = threading.Lock()


def seed_rng(seed: int | None) -> None:
    """Fix the random draw used for requests without a routing key (tests)."""
    global _rng
    with _rng_lock:
        _rng = random.Random(seed)


def routing_bucket(deployment_id: str, key: str) -> float:
    """A stable position in ``[0, 100)`` for ``key`` on this deployment."""
    digest = hashlib.sha256(f"{deployment_id}:{key}".encode()).digest()
    return int.from_bytes(digest[:8], "big") / 2**64 * 100.0


def pick_route(
    db: Session, d: Deployment, routing_key: str | None
) -> DeploymentChallenger | None:
    """The split challenger that answers this request, or ``None`` (the champion).

    Challengers take consecutive slices of ``[0, 100)`` in creation order, so
    growing one share does not move the others' existing keys more than it must.
    """
    rows = db.scalars(
        select(DeploymentChallenger)
        .where(
            DeploymentChallenger.deployment_id == d.id,
            DeploymentChallenger.mode == "split",
            DeploymentChallenger.split_percent > 0,
        )
        .order_by(DeploymentChallenger.created_at, DeploymentChallenger.id)
    ).all()
    if not rows:
        return None
    if routing_key:
        u = routing_bucket(d.id, routing_key)
    else:
        with _rng_lock:
            u = _rng.random() * 100.0
    edge = 0.0
    for c in rows:
        edge += c.split_percent
        if u < edge:
            return c
    return None


# ------------------------------------------------------------------ guards


def _limits(db: Session, workspace_id: str):
    _plan, limits = plans._workspace_limits(db, workspace_id)
    return limits


def split_used(db: Session, deployment_id: str, *, excluding: str | None = None) -> int:
    rows = db.scalars(
        select(DeploymentChallenger).where(
            DeploymentChallenger.deployment_id == deployment_id,
            DeploymentChallenger.mode == "split",
        )
    ).all()
    return sum(c.split_percent for c in rows if c.id != excluding)


def active_count(db: Session, deployment_id: str) -> int:
    """Challengers that count against the plan (a former champion does not)."""
    rows = db.scalars(
        select(DeploymentChallenger.id).where(
            DeploymentChallenger.deployment_id == deployment_id,
            DeploymentChallenger.former_champion.is_(False),
        )
    ).all()
    return len(rows)


def plan_caps(db: Session, workspace_id: str) -> tuple[int | None, int]:
    """``(max challengers, max total split percent)`` of the workspace's plan."""
    limits = _limits(db, workspace_id)
    max_ch = limits.max_challengers if limits is not None else None
    max_split = limits.max_split_percent if limits is not None else None
    return max_ch, 100 if max_split is None else max_split


def check_can_add(db: Session, d: Deployment) -> None:
    max_ch, _ = plan_caps(db, d.workspace_id)
    if max_ch is not None and active_count(db, d.id) + 1 > max_ch:
        raise ApiError(
            status.HTTP_402_PAYMENT_REQUIRED,
            "challenger_limit_reached",
            f"This account allows {max_ch} challenger(s) per deployment. "
            "Remove one, or see the Usage page for your evaluation limits.",
            max=max_ch,
        )


def check_split(db: Session, d: Deployment, percent: int, *, excluding: str | None = None) -> None:
    """Total split (all challengers) must fit the plan and 100."""
    _, max_split = plan_caps(db, d.workspace_id)
    total = split_used(db, d.id, excluding=excluding) + percent
    if total > max_split:
        raise ApiError(
            status.HTTP_402_PAYMENT_REQUIRED,
            "challenger_split_limit",
            f"Challengers may answer at most {max_split}% of the traffic on this account "
            f"(this would be {total}%). Lower the shares, or see the Usage page for "
            "your evaluation limits.",
            max=max_split,
            requested=total,
        )


def check_same_schema(champion: Pipeline, challenger: Pipeline, slug: str) -> None:
    """All models of a deployment take the same input columns, or 422."""
    reg = get_registry()
    try:
        a = reg.input_columns(slug, champion.stored_path)
        b = reg.input_columns(challenger_key(slug, "probe-" + challenger.id), challenger.stored_path)
    except Exception as exc:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "challenger_model_unreadable",
            "the model file of this challenger could not be read",
        ) from exc
    finally:
        reg.evict(challenger_key(slug, "probe-" + challenger.id))
    if a is None and b is None:
        return
    sa, sb = set(a or []), set(b or [])
    if a is None or b is None or sa != sb:
        missing = sorted(sa - sb)
        extra = sorted(sb - sa)
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "challenger_schema_mismatch",
            "this model does not take the same input columns as the deployment's model. "
            f"Columns it lacks: {', '.join(missing) or 'none'}. "
            f"Columns it adds: {', '.join(extra) or 'none'}.",
            missing=", ".join(missing) or "none",
            extra=", ".join(extra) or "none",
        )


# ------------------------------------------------------------- shadow queue


@dataclass
class ShadowJob:
    challenger_id: str
    deployment_id: str
    slug: str
    path: str
    request_id: str
    rows: list[dict]
    # Where the deployment's models run (``serving_ops.gateway.ServingTarget``);
    # ``None`` = in-process. Shadow copies of a dedicated deployment are mirrored
    # to its runtime, not scored in the API process.
    target: Any = None


class ShadowDispatcher:
    """Bounded queue plus a few daemon workers scoring shadow copies."""

    def __init__(self, size: int, workers: int) -> None:
        self._q: queue.Queue[ShadowJob] = queue.Queue(maxsize=size)
        self._workers = workers
        self._threads: list[threading.Thread] = []
        self._lock = threading.Lock()
        self._pending_drops: dict[str, int] = {}
        self.dropped_total = 0

    def submit(self, job: ShadowJob) -> bool:
        """Queue ``job`` without ever blocking; ``False`` when it was dropped."""
        self._ensure_workers()
        try:
            self._q.put_nowait(job)
            return True
        except queue.Full:
            self.note_drop(job.challenger_id)
            return False

    def note_drop(self, challenger_id: str) -> None:
        with self._lock:
            self.dropped_total += 1
            self._pending_drops[challenger_id] = self._pending_drops.get(challenger_id, 0) + 1

    def _ensure_workers(self) -> None:
        with self._lock:
            self._threads = [t for t in self._threads if t.is_alive()]
            while len(self._threads) < self._workers:
                t = threading.Thread(target=self._run, name="challenger-shadow", daemon=True)
                t.start()
                self._threads.append(t)

    def _run(self) -> None:
        while True:
            try:
                job = self._q.get(timeout=1.0)
            except queue.Empty:
                self.flush_drops()
                continue
            try:
                _score_shadow(job)
            except Exception:  # noqa: BLE001 - a shadow copy can never hurt anyone
                _log.warning("shadow scoring failed", exc_info=True)
            finally:
                self._q.task_done()
            self.flush_drops()

    def flush_drops(self) -> None:
        with self._lock:
            drops, self._pending_drops = self._pending_drops, {}
        if not drops:
            return
        from pycaret_server.db import session as sess_mod

        try:
            with sess_mod.session_factory() as db:
                for cid, n in drops.items():
                    db.execute(
                        update(DeploymentChallenger)
                        .where(DeploymentChallenger.id == cid)
                        .values(dropped_count=DeploymentChallenger.dropped_count + n)
                    )
                db.commit()
        except Exception:  # noqa: BLE001
            _log.warning("could not store shadow drop counters", exc_info=True)

    def drain(self) -> None:
        """Wait until every queued copy is scored and counters are stored (tests, shutdown)."""
        self._ensure_workers()
        self._q.join()
        self.flush_drops()


_dispatcher: ShadowDispatcher | None = None
_dispatcher_lock = threading.Lock()


def get_dispatcher() -> ShadowDispatcher:
    global _dispatcher
    with _dispatcher_lock:
        if _dispatcher is None:
            s = get_settings()
            _dispatcher = ShadowDispatcher(
                s.challenger_shadow_queue_size, s.challenger_shadow_workers
            )
        return _dispatcher


def reset_dispatcher() -> None:
    """For test fixtures: the next call builds a fresh queue from the settings."""
    global _dispatcher
    with _dispatcher_lock:
        _dispatcher = None


def _values(preds: list[dict]) -> list[Any]:
    return [p.get("prediction") for p in preds[:MAX_LOGGED_PREDICTIONS]]


def _score_shadow(job: ShadowJob) -> None:
    from pycaret_server.db import session as sess_mod

    status_, error, latency, values = "ok", None, None, None
    try:
        key = challenger_key(job.slug, job.challenger_id)
        if job.target is not None:
            preds, latency, _ignored = job.target.predict(key, job.path, job.rows)
        else:
            preds, latency = get_registry().predict(key, job.path, job.rows)
        values = _values(preds)
    except Exception as exc:  # noqa: BLE001
        status_, error = "error", f"{type(exc).__name__}: {exc}"[:2000]
    with sess_mod.session_factory() as db:
        if db.get(DeploymentChallenger, job.challenger_id) is None:
            return  # removed or promoted while the copy waited
        db.add(
            ChallengerLog(
                challenger_id=job.challenger_id,
                deployment_id=job.deployment_id,
                request_id=job.request_id,
                served=False,
                n_rows=len(job.rows),
                latency_ms=latency,
                status=status_,
                error=error,
                predictions=values,
            )
        )
        db.commit()


def submit_shadows(
    db: Session, d: Deployment, request_id: str, rows: list[dict], *, target: Any = None
) -> None:
    """Hand a copy of a served request to every shadow challenger (never blocks).

    ``target`` (a ``ServingTarget``) mirrors the copies to the deployment's serving
    runtime when it has one.
    """
    shadows = db.scalars(
        select(DeploymentChallenger).where(
            DeploymentChallenger.deployment_id == d.id, DeploymentChallenger.mode == "shadow"
        )
    ).all()
    if not shadows:
        return
    disp = get_dispatcher()
    too_big = len(rows) > get_settings().challenger_shadow_max_rows
    paths = {
        p.id: p.stored_path
        for p in db.scalars(
            select(Pipeline).where(Pipeline.id.in_([c.pipeline_id for c in shadows]))
        ).all()
    }
    copy = [dict(r) for r in rows if isinstance(r, dict)]
    for c in shadows:
        path = paths.get(c.pipeline_id)
        if path is None or too_big:
            disp.note_drop(c.id)
            continue
        disp.submit(
            ShadowJob(
                c.id,
                d.id,
                d.endpoint_slug,
                path,
                request_id,
                copy,
                target if target is not None and getattr(target, "dedicated", False) else None,
            )
        )


# --------------------------------------------------------------- serving


def served_model_block(db: Session, c: DeploymentChallenger) -> dict[str, Any] | None:
    """The ``model`` block of a challenger (never raises)."""
    try:
        pipe = db.get(Pipeline, c.pipeline_id)
        trial = db.get(Trial, c.trial_id) if c.trial_id else None
        version = None
        if c.registered_model_version_id:
            v = db.get(RegisteredModelVersion, c.registered_model_version_id)
            version = v.version if v is not None else None
        return model_block(db, pipeline=pipe, trial=trial, run_id=c.run_id, version=version)
    except Exception:  # noqa: BLE001
        _log.warning("model block of challenger %s unavailable", c.id, exc_info=True)
        return None


def record_served(
    db: Session,
    c: DeploymentChallenger,
    d: Deployment,
    request_id: str,
    n_rows: int,
    *,
    latency: float | None,
    preds: list[dict] | None,
    error: str | None,
) -> None:
    db.add(
        ChallengerLog(
            challenger_id=c.id,
            deployment_id=d.id,
            request_id=request_id,
            served=True,
            n_rows=n_rows,
            latency_ms=latency,
            status="ok" if error is None else "error",
            error=error,
            predictions=_values(preds) if preds else None,
        )
    )


# ------------------------------------------------------------- comparison


def _is_regression(task: str | None, actuals: list[Any]) -> bool:
    if task:
        return str(task).lower().startswith("regress")
    return bool(actuals) and all(
        isinstance(a, float) and not isinstance(a, bool) for a in actuals
    )


def _num(v: Any) -> float | None:
    if isinstance(v, bool):
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _same(a: Any, b: Any) -> bool:
    fa, fb = _num(a), _num(b)
    if fa is not None and fb is not None and not (float(fa).is_integer() and float(fb).is_integer()):
        return abs(fa - fb) <= max(1e-9, 0.05 * max(abs(fa), abs(fb)))
    return str(a) == str(b)


def _metric(pairs: list[tuple[Any, Any]], regression: bool) -> dict[str, Any]:
    if regression:
        errs = [
            abs(p - a)
            for p, a in ((_num(p), _num(a)) for p, a in pairs)
            if p is not None and a is not None
        ]
        return {"n": len(errs), "value": sum(errs) / len(errs) if errs else None}
    ok = [str(p) == str(a) for p, a in pairs]
    return {"n": len(ok), "value": sum(ok) / len(ok) if ok else None}


def verdict(challenger: dict[str, Any], champion: dict[str, Any], *, higher_is_better: bool) -> str:
    """``better`` / ``worse`` / ``no_clear_difference`` / ``not_enough_data``.

    Both metrics are over the same requests (the ones both models answered and
    that have an actual). Fewer than ``MIN_ACTUALS`` of them, or a gap under
    ``VERDICT_MARGIN`` of the champion's value, says nothing either way.
    """
    c, ch = challenger.get("value"), champion.get("value")
    if c is None or ch is None or min(challenger.get("n", 0), champion.get("n", 0)) < MIN_ACTUALS:
        return "not_enough_data"
    gain = (c - ch) if higher_is_better else (ch - c)
    if abs(gain) <= VERDICT_MARGIN * abs(ch):
        return "no_clear_difference"
    return "better" if gain > 0 else "worse"


def _percentile(values: list[float], q: float) -> float | None:
    if not values:
        return None
    s = sorted(values)
    return s[min(len(s) - 1, int(len(s) * q))]


def _actuals_of(log: PredictionLog) -> dict[int, Any]:
    raw = (log.meta or {}).get("actuals")
    out: dict[int, Any] = {}
    if isinstance(raw, dict):
        for k, v in raw.items():
            try:
                out[int(k)] = v
            except (TypeError, ValueError):
                continue
    return out


def _champion_values(log: PredictionLog) -> list[Any]:
    return [r.get("prediction") for r in (log.response_sample or []) if isinstance(r, dict)]


def comparison(
    db: Session, d: Deployment, *, days: int = 30, task: str | None = None
) -> dict[str, Any]:
    """Champion against every challenger over the last ``days`` days."""
    since = datetime.now(UTC) - timedelta(days=days)
    plogs = db.scalars(
        select(PredictionLog)
        .where(PredictionLog.deployment_id == d.id, PredictionLog.created_at >= since)
        .order_by(PredictionLog.created_at.desc())
        .limit(MAX_COMPARED_LOGS)
    ).all()
    by_request = {p.request_id: p for p in plogs}
    champ_logs = [p for p in plogs if not (p.meta or {}).get("challenger_id")]
    all_actuals = [a for p in plogs for a in _actuals_of(p).values()]
    regression = _is_regression(task, all_actuals)

    def pairs_for(preds: list[Any], log: PredictionLog | None) -> list[tuple[Any, Any]]:
        if log is None:
            return []
        act = _actuals_of(log)
        return [(preds[i], v) for i, v in act.items() if 0 <= i < len(preds)]

    champ_pairs: list[tuple[Any, Any]] = []
    for p in champ_logs:
        if p.status == "ok":
            champ_pairs += pairs_for(_champion_values(p), p)
    ok_champ = [p for p in champ_logs if p.status == "ok"]
    lat = [p.latency_ms for p in ok_champ if p.latency_ms is not None]
    champion = {
        "requests": len(champ_logs),
        "rows": sum(p.n_rows for p in champ_logs),
        "error_rate": (len(champ_logs) - len(ok_champ)) / len(champ_logs) if champ_logs else None,
        "p50_latency_ms": _percentile(lat, 0.5),
        "p95_latency_ms": _percentile(lat, 0.95),
        "with_actuals": _metric(champ_pairs, regression),
        "model": _champion_block(db, d),
    }

    items = []
    rows = db.scalars(
        select(DeploymentChallenger)
        .where(DeploymentChallenger.deployment_id == d.id)
        .order_by(DeploymentChallenger.created_at, DeploymentChallenger.id)
    ).all()
    for c in rows:
        logs = db.scalars(
            select(ChallengerLog)
            .where(ChallengerLog.challenger_id == c.id, ChallengerLog.created_at >= since)
            .order_by(ChallengerLog.created_at.desc())
            .limit(MAX_COMPARED_LOGS)
        ).all()
        ok = [log for log in logs if log.status == "ok"]
        clat = [log.latency_ms for log in ok if log.latency_ms is not None]
        agree = compared = 0
        c_pairs: list[tuple[Any, Any]] = []
        same_c_pairs: list[tuple[Any, Any]] = []
        same_champ_pairs: list[tuple[Any, Any]] = []
        for log in ok:
            plog = by_request.get(log.request_id)
            preds = log.predictions or []
            if not log.served and plog is not None and plog.status == "ok":
                cv = _champion_values(plog)
                for a, b in zip(preds, cv, strict=False):
                    compared += 1
                    agree += _same(a, b)
                # Both answered this request: the only rows they are compared on.
                same_champ_pairs += pairs_for(cv, plog)
                same_c_pairs += pairs_for(preds, plog)
            c_pairs += pairs_for(preds, plog)
        metric = _metric(c_pairs, regression)
        champ_same = _metric(same_champ_pairs, regression)
        c_same = _metric(same_c_pairs, regression)
        delta = None
        if c_same["value"] is not None and champ_same["value"] is not None:
            delta = c_same["value"] - champ_same["value"]
        items.append(
            {
                **serialise_challenger(db, c),
                "requests": len(logs),
                "served_requests": sum(1 for log in logs if log.served),
                "error_rate": (len(logs) - len(ok)) / len(logs) if logs else None,
                "p50_latency_ms": _percentile(clat, 0.5),
                "p95_latency_ms": _percentile(clat, 0.95),
                "agreement_rate": agree / compared if compared else None,
                "agreement_rows": compared,
                "with_actuals": metric,
                "champion_same_requests": champ_same,
                "challenger_same_requests": c_same,
                "delta": delta,
                "verdict": verdict(c_same, champ_same, higher_is_better=not regression),
                "enough_actuals": metric["n"] >= MIN_ACTUALS,
            }
        )
    return {
        "days": days,
        "metric": "mae" if regression else "accuracy",
        "higher_is_better": not regression,
        "min_actuals": MIN_ACTUALS,
        "verdict_margin": VERDICT_MARGIN,
        "champion": champion,
        "challengers": items,
        "shadow_queue_dropped": get_dispatcher().dropped_total,
    }


def _champion_block(db: Session, d: Deployment) -> dict[str, Any] | None:
    from pycaret_server.model_identity import deployment_model_block

    return deployment_model_block(db, d)


def serialise_challenger(db: Session, c: DeploymentChallenger) -> dict[str, Any]:
    return {
        "id": c.id,
        "deployment_id": c.deployment_id,
        "pipeline_id": c.pipeline_id,
        "registered_model_version_id": c.registered_model_version_id,
        "label": c.label,
        "mode": c.mode,
        "split_percent": c.split_percent if c.mode == "split" else 0,
        "former_champion": c.former_champion,
        "dropped_count": c.dropped_count,
        "created_at": c.created_at,
        "model": served_model_block(db, c),
    }


# ---------------------------------------------------------------- promote


def promote_now(
    db: Session, d: Deployment, c: DeploymentChallenger, actor_id: str, *, summary: dict | None = None
) -> Deployment:
    """Make ``c`` the champion. The old champion stays as a paused former champion.

    Rolling back is promoting that former champion again. When both models are
    versions of one registered model, the registry's production version follows.
    """
    old_pipeline_id = d.pipeline_id
    old = DeploymentChallenger(
        deployment_id=d.id,
        workspace_id=d.workspace_id,
        pipeline_id=old_pipeline_id,
        registered_model_version_id=d.registered_model_version_id,
        trial_id=d.trial_id,
        run_id=d.run_id,
        label=None,
        mode="paused",
        split_percent=0,
        former_champion=True,
        created_by=actor_id,
    )
    # One row per model: a former champion that comes back leaves its slot.
    for other in db.scalars(
        select(DeploymentChallenger).where(
            DeploymentChallenger.deployment_id == d.id,
            DeploymentChallenger.pipeline_id == old_pipeline_id,
        )
    ).all():
        db.delete(other)

    old_version_id = d.registered_model_version_id
    d.pipeline_id = c.pipeline_id
    d.trial_id = c.trial_id
    d.run_id = c.run_id
    new_v = (
        db.get(RegisteredModelVersion, c.registered_model_version_id)
        if c.registered_model_version_id
        else None
    )
    if new_v is not None:
        rm = db.get(RegisteredModel, new_v.registered_model_id)
        d.registered_model_id = new_v.registered_model_id
        d.registered_model_version_id = new_v.id
        if rm is not None and old_version_id and rm.current_version_id in (None, old_version_id):
            old_v = db.get(RegisteredModelVersion, old_version_id)
            if old_v is not None and old_v.registered_model_id == rm.id and old_v.id != new_v.id:
                old_v.status = "archived"
            new_v.status = "production"
            new_v.promoted_by = actor_id
            new_v.promoted_at = datetime.now(UTC)
            rm.current_version_id = new_v.id
    d.live_since = datetime.now(UTC)
    # The action rule follows the new champion (recalculated, never dropped silently).
    from pycaret_server.api.decision import recalibrate_rule

    recalibrate_rule(db, d, actor_id=actor_id)
    db.delete(c)
    db.add(old)
    db.commit()
    db.refresh(d)
    reg = get_registry()
    reg.evict(d.endpoint_slug)
    reg.evict(challenger_key(d.endpoint_slug, c.id))
    return d
