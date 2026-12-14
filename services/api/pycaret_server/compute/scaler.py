"""The pool scaler: bind queued work to pool nodes, launch nodes, notice preemption, scale to zero.

A **pool node** is one compute agent the platform launches as a Kubernetes Job (the same
image and protocol as a bring-your-own agent). Work for a pool is a ``jobs`` row with
``queue="pool"`` and no agent yet; ``requested_resources`` carries ``pool_id``,
``workspace_id``, ``project_id`` and the ``gang`` key (the training job + attempt; one
node per member). One tick (leader-gated, every ``k8s_scaler_interval_seconds``):

1. **reconcile** every active node with its pod: running / idle / busy, or gone. A pod
   that was preempted, evicted or vanished marks the node ``preempted``; its training
   node fails with ``training_node_preempted`` (resumed without using a retry) and its
   AutoML trial goes back to the pool queue.
2. **schedule** pending gangs by project priority, then fair share (the project holding
   least of its quota), then age. A gang starts only when the project's quota and the
   pool (``max_nodes``, the evaluation ``max_pool_nodes``) have room for all its nodes;
   otherwise it waits and the reason is kept on the job (``requested_resources.wait``).
   Idle nodes are reused before new ones are launched. In a multi-node gang, rank 0 is
   bound at once; the other ranks are bound when rank 0 has reported its pod address.
3. **expire** work waiting longer than the pool's ``max_queue_seconds``.
4. **scale down** idle nodes past ``idle_seconds`` down to ``min_nodes`` (0 = scale to zero)
   and keep ``min_nodes`` warm.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server.compute import k8s
from pycaret_server.compute import manifests as mf
from pycaret_server.compute import quotas as qt
from pycaret_server.compute.models import NODE_ACTIVE, ComputeCluster, ComputePool, ComputePoolNode
from pycaret_server.config import get_settings

_log = logging.getLogger("pycaret.compute.scaler")

QUEUE = "pool"
PREEMPT_REASONS = {"Preempted", "Evicted", "Shutdown", "NodeShutdown", "Terminated", "NodeLost",
                   "DeadlineExceeded"}
#: A pod not yet listed this long after launch is considered gone (Job controller lag).
POD_APPEAR_GRACE_SECONDS = 60


def _now() -> datetime:
    return datetime.now(UTC)


def _aware(dt: datetime | None) -> datetime | None:
    if dt is not None and dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt


# ------------------------------------------------------------------ helpers


def rr(job: Any) -> dict[str, Any]:
    return dict(job.requested_resources or {})


def pool_jobs(db: Session, pool_id: str) -> list[Any]:
    """Queued pool work for ``pool_id`` not bound to an agent yet (oldest first)."""
    from pycaret_server.db import Job

    rows = db.scalars(
        select(Job).where(Job.queue == QUEUE, Job.status == "queued", Job.agent_id.is_(None))
        .order_by(Job.created_at)
    ).all()
    return [j for j in rows if str(rr(j).get("pool_id") or "") == pool_id]


def active_nodes(db: Session, pool_id: str) -> list[ComputePoolNode]:
    return list(db.scalars(select(ComputePoolNode).where(
        ComputePoolNode.pool_id == pool_id, ComputePoolNode.status.in_(NODE_ACTIVE)
    ).order_by(ComputePoolNode.created_at)).all())


def workspace_active_nodes(db: Session, ws_id: str) -> int:
    return len(db.scalars(select(ComputePoolNode.id).where(
        ComputePoolNode.workspace_id == ws_id, ComputePoolNode.status.in_(NODE_ACTIVE))).all())


def _api_url() -> str:
    s = get_settings()
    return (s.k8s_agent_url or s.public_base_url or "").rstrip("/")


def _image(pool: ComputePool) -> str:
    if pool.image:
        return pool.image
    s = get_settings()
    if s.k8s_agent_image:
        return s.k8s_agent_image
    from pycaret_server.api.compute_agents import agent_image

    return agent_image()


def _set_wait(job: Any, reason: str | None) -> None:
    r = rr(job)
    if r.get("wait") != reason:
        if reason is None:
            r.pop("wait", None)
        else:
            r["wait"] = reason
        job.requested_resources = r


# ------------------------------------------------------------------ node lifecycle


def launch_node(db: Session, pool: ComputePool, kc: Any, *, job: Any | None = None) -> ComputePoolNode | None:
    """Mint an agent, create its Secret + Job. ``None`` (and the reason logged) on failure."""
    from pycaret_server.agents.auth import mint_token
    from pycaret_server.db import ComputeAgent

    plaintext, prefix, digest = mint_token()
    node = ComputePoolNode(
        pool_id=pool.id, workspace_id=pool.workspace_id, status="launching", spot=bool(pool.spot),
        cpu=float(pool.cpu), memory_gb=float(pool.memory_gb), gpu_count=int(pool.gpu_count),
        k8s_name=mf.dns_name("mlfa", pool.id[:8]), launched_at=_now(),
    )
    agent = ComputeAgent(
        workspace_id=pool.workspace_id, name=f"pool {pool.name} {node.k8s_name[-6:]}"[:128],
        token_hash=digest, token_prefix=prefix, pool_id=pool.id,
    )
    db.add(agent)
    db.flush()
    node.agent_id = agent.id
    db.add(node)
    db.flush()
    objs = mf.pool_node(
        pool, node_id=node.id, name=node.k8s_name, image=_image(pool), api_url=_api_url(),
        idle_exit_seconds=max(60, int(pool.idle_seconds) + 120),
    )
    objs[0]["stringData"]["token"] = plaintext
    try:
        for obj in objs:
            kc.create(obj)
    except k8s.KubeError as exc:
        agent.revoked_at = _now()
        node.status = "failed"
        node.reason = f"{exc.reason}: {exc.message}"[:300]
        node.stopped_at = _now()
        _cleanup(kc, node)
        db.flush()
        _log.warning("pool %s: could not launch a node: %s", pool.id, exc.message)
        return None
    if job is not None:
        node.project_id = rr(job).get("project_id")
    return node


def _cleanup(kc: Any, node: ComputePoolNode) -> None:
    for kind, name in (("Job", node.k8s_name), ("Secret", f"{node.k8s_name}-token"[:63])):
        try:
            kc.delete(kind, name)
        except k8s.KubeError:
            _log.info("could not delete %s %s", kind, name, exc_info=True)


def stop_node(db: Session, node: ComputePoolNode, kc: Any | None, status: str, reason: str) -> None:
    """End a node: its work goes back to the queue (or fails), the agent is revoked, the pod deleted."""
    from pycaret_server.db import ComputeAgent

    _release_work(db, node, preempted=status == "preempted", reason=reason)
    agent = db.get(ComputeAgent, node.agent_id) if node.agent_id else None
    if agent is not None and agent.revoked_at is None:
        agent.revoked_at = _now()
    node.status = status
    node.reason = reason[:300]
    node.stopped_at = _now()
    node.job_id = None
    if kc is not None:
        _cleanup(kc, node)
    db.flush()


def stop_all_nodes(db: Session, pool: ComputePool, reason: str) -> int:
    nodes = active_nodes(db, pool.id)
    if not nodes:
        return 0
    cluster = db.get(ComputeCluster, pool.cluster_id)
    kc = None
    try:
        from pycaret_server.compute.service import client_for

        kc = client_for(cluster) if cluster is not None else None
    except k8s.KubeError:
        kc = None
    try:
        for n in nodes:
            stop_node(db, n, kc, "stopped", reason)
    finally:
        if kc is not None:
            kc.close()
    db.commit()
    return len(nodes)


def _release_work(db: Session, node: ComputePoolNode, *, preempted: bool, reason: str) -> None:
    """Work bound to the node's agent: unbind what has not started; fail / requeue what runs."""
    from pycaret_server.agents import service as agent_svc
    from pycaret_server.db import Job, TrainingJob
    from pycaret_server.dltrain import jobs as jobsvc

    if not node.agent_id:
        return
    rows = db.scalars(select(Job).where(Job.agent_id == node.agent_id, Job.status.in_(("queued", "running")))).all()
    for job in rows:
        if job.queue != QUEUE:
            continue
        if job.status == "queued":
            job.agent_id = None
            _set_wait(job, None)
            continue
        if job.kind == jobsvc.KIND:
            tj = db.get(TrainingJob, str((job.payload or {}).get("training_job_id") or ""))
            job.status = "failed"
            job.finished_at = _now()
            job.locked_by = None
            job.error = reason[:2000]
            db.flush()
            if tj is not None:
                code = "training_node_preempted" if preempted else "training_node_lost"
                jobsvc.node_failed(db, tj, job, code, reason)
        elif job.kind == "trial":
            if agent_svc.requeue_job(db, job, "pool node " + ("preempted" if preempted else "stopped")):
                db.refresh(job)
                job.agent_id = None
                from pycaret_server.db import Trial

                tid = (job.payload or {}).get("trial_id")
                trial = db.get(Trial, tid) if isinstance(tid, str) else None
                if trial is not None:
                    trial.agent_id = None
        else:
            agent_svc.fail_job(db, job, "agent_lost", "the compute agent stopped responding")
    db.flush()


# ------------------------------------------------------------------ reconcile


def _pod_state(pod: dict[str, Any] | None) -> str:
    """``pending`` | ``running`` | ``succeeded`` | ``failed`` | ``preempted`` | ``gone``."""
    if pod is None:
        return "gone"
    st = pod.get("status") or {}
    if (pod.get("metadata") or {}).get("deletionTimestamp"):
        return "preempted"
    for c in st.get("conditions") or []:
        if c.get("type") == "DisruptionTarget" and str(c.get("status")) == "True":
            return "preempted"
    if st.get("reason") in PREEMPT_REASONS:
        return "preempted"
    phase = st.get("phase")
    return {"Pending": "pending", "Running": "running", "Succeeded": "succeeded", "Failed": "failed"}.get(
        phase or "", "pending")


def _busy_job(db: Session, agent_id: str | None) -> Any | None:
    from pycaret_server.db import Job

    if not agent_id:
        return None
    return db.scalar(select(Job).where(Job.agent_id == agent_id, Job.status.in_(("queued", "running")))
                     .order_by(Job.created_at).limit(1))


def reconcile(db: Session, pool: ComputePool, kc: Any, now: datetime) -> dict[str, int]:
    from pycaret_server.agents.auth import status_of
    from pycaret_server.db import ComputeAgent

    out = {"preempted": 0, "failed": 0, "exited": 0, "ready": 0}
    nodes = active_nodes(db, pool.id)
    if not nodes:
        return out
    pods: dict[str, dict[str, Any]] = {}
    for pod in kc.list("Pod", f"{mf.POOL_LABEL}={pool.id}"):
        nid = ((pod.get("metadata") or {}).get("labels") or {}).get(mf.NODE_LABEL)
        if nid:
            pods[nid] = pod
    timeout = get_settings().k8s_node_start_timeout_seconds
    for node in nodes:
        state = _pod_state(pods.get(node.id))
        launched = _aware(node.launched_at) or now
        age = (now - launched).total_seconds()
        if state == "gone" and age < POD_APPEAR_GRACE_SECONDS:
            continue
        if state in ("gone", "preempted"):
            spotish = node.spot or state == "preempted"
            stop_node(db, node, kc, "preempted" if spotish else "failed",
                      "the node was preempted" if spotish else "the node's pod disappeared")
            out["preempted" if spotish else "failed"] += 1
            continue
        if state == "failed":
            stop_node(db, node, kc, "failed", "the node's pod failed")
            out["failed"] += 1
            continue
        if state == "succeeded":
            stop_node(db, node, kc, "stopped", "the agent exited (idle)")
            out["exited"] += 1
            continue
        agent = db.get(ComputeAgent, node.agent_id) if node.agent_id else None
        online = agent is not None and status_of(agent, now) == "online"
        if node.status == "launching":
            if not online:
                if age > timeout:
                    stop_node(db, node, kc, "failed", "the node did not start in time")
                    out["failed"] += 1
                continue
            node.ready_at = now
            out["ready"] += 1
        job = _busy_job(db, node.agent_id)
        if job is not None:
            node.status = "running"
            node.job_id = job.id
            node.last_busy_at = now
        elif node.job_id and node.status == "launching":
            pass
        else:
            if node.status != "idle":
                node.last_busy_at = now  # idle from now on: the idle timer starts here
            node.status = "idle"
            # A reservation (gang rank > 0) whose job ended or started elsewhere is dropped.
            if node.job_id and not _reserved_job_waiting(db, node.job_id):
                node.job_id = None
            elif not node.job_id:
                node.project_id = None
    db.flush()
    return out


def _reserved_job_waiting(db: Session, job_id: str) -> bool:
    from pycaret_server.db import Job

    j = db.get(Job, job_id)
    return j is not None and j.status == "queued" and j.agent_id is None


# ------------------------------------------------------------------ schedule


def _gangs(jobs: list[Any]) -> list[list[Any]]:
    by: dict[str, list[Any]] = {}
    for j in jobs:
        by.setdefault(str(rr(j).get("gang") or j.id), []).append(j)
    out = []
    for members in by.values():
        members.sort(key=lambda j: int((j.payload or {}).get("node_rank") or 0))
        out.append(members)
    return out


def _bind(db: Session, job: Any, node: ComputePoolNode) -> None:
    from pycaret_server.db import TrainingJob, Trial
    from pycaret_server.dltrain import jobs as jobsvc

    job.agent_id = node.agent_id
    _set_wait(job, None)
    node.job_id = job.id
    node.project_id = rr(job).get("project_id")
    if node.status == "idle":
        node.status = "running"
        node.last_busy_at = _now()
    if job.kind == jobsvc.KIND:
        tj = db.get(TrainingJob, str((job.payload or {}).get("training_job_id") or ""))
        if tj is not None:
            spec = dict(tj.spec or {})
            ids = list(spec.get("agent_ids") or [])
            rank = int((job.payload or {}).get("node_rank") or 0)
            while len(ids) <= rank:
                ids.append(None)
            ids[rank] = node.agent_id
            spec["agent_ids"] = ids
            tj.spec = spec
            jobsvc.system_log(db, tj, f"node {rank} placed on pool node {node.k8s_name}", rank)
    elif job.kind == "trial":
        tid = (job.payload or {}).get("trial_id")
        trial = db.get(Trial, tid) if isinstance(tid, str) else None
        if trial is not None:
            trial.agent_id = node.agent_id
            trial.origin = "agent"


def _master_ready(db: Session, gang: list[Any]) -> bool:
    """Rank 0 of the gang is bound and its agent reported the address the others dial."""
    from pycaret_server.db import ComputeAgent, Job

    rank0 = db.get(Job, gang[0].id) if gang else None
    if rank0 is None or rank0.agent_id is None:
        return False
    agent = db.get(ComputeAgent, rank0.agent_id)
    return bool(agent is not None and (agent.info or {}).get("advertise_addr"))


def _finish_reservations(db: Session, pool: ComputePool) -> int:
    """Bind gang members whose node was reserved, once rank 0's address is known."""
    from pycaret_server.db import Job

    n = 0
    for node in active_nodes(db, pool.id):
        if not node.job_id or node.status not in ("launching", "idle", "running"):
            continue
        job = db.get(Job, node.job_id)
        if job is None or job.status != "queued" or job.agent_id is not None:
            continue
        gang_key = rr(job).get("gang")
        rank0 = None
        if gang_key:
            for j in pool_jobs_all_ranks(db, str(gang_key)):
                if int((j.payload or {}).get("node_rank") or 0) == 0:
                    rank0 = j
        if rank0 is None or _master_ready(db, [rank0]):
            _bind(db, job, node)
            n += 1
    return n


def pool_jobs_all_ranks(db: Session, gang_key: str) -> list[Any]:
    from pycaret_server.db import Job

    rows = db.scalars(select(Job).where(Job.queue == QUEUE, Job.status.in_(("queued", "running")))).all()
    return [j for j in rows if str(rr(j).get("gang") or "") == gang_key]


def schedule(db: Session, pool: ComputePool, kc: Any, now: datetime) -> dict[str, int]:
    from pycaret_server.compute.service import cap

    out = {"bound": 0, "launched": 0, "waiting": 0}
    out["bound"] += _finish_reservations(db, pool)
    nodes = active_nodes(db, pool.id)
    reserved = {n.job_id for n in nodes if n.job_id}
    pending = [j for j in pool_jobs(db, pool.id) if j.id not in reserved]
    if not pending:
        return out
    prio_cache: dict[str, str] = {}
    usage: dict[str, qt.Usage] = {}
    quota_rows: dict[str, Any] = {}

    def project_usage(pid: str | None) -> qt.Usage:
        if not pid:
            return qt.Usage()
        if pid not in usage:
            usage[pid] = qt.pool_usage(db, pid)
        return usage[pid]

    def quota(pid: str | None) -> Any:
        if not pid:
            return None
        if pid not in quota_rows:
            quota_rows[pid] = qt.get_quota(db, pid)
        return quota_rows[pid]

    def share(pid: str | None) -> float:
        q, u = quota(pid), project_usage(pid)
        if q is None or not q.max_cpu:
            return u.cpu / 1000.0
        return u.cpu / float(q.max_cpu)

    gangs = _gangs(pending)
    gangs.sort(key=lambda g: (
        -qt.PRIORITY_RANK.get(qt.priority_of(db, rr(g[0]).get("project_id"), prio_cache), 1),
        share(rr(g[0]).get("project_id")),
        _aware(g[0].created_at) or now,
    ))
    ws_cap = cap(db, pool.workspace_id, "max_pool_nodes")
    api_ready = bool(_api_url())
    for gang in gangs:
        pid = rr(gang[0]).get("project_id")
        need = qt.Need(float(pool.cpu), float(pool.memory_gb), int(pool.gpu_count), nodes=len(gang))
        hit = qt.admits(quota(pid), project_usage(pid), need)
        if hit:
            for j in gang:
                _set_wait(j, f"quota_{hit}")
            out["waiting"] += 1
            continue
        nodes = active_nodes(db, pool.id)
        idle = [n for n in nodes if n.status == "idle" and not n.job_id]
        new_needed = max(0, len(gang) - len(idle))
        ws_nodes = workspace_active_nodes(db, pool.workspace_id)
        if new_needed and (len(nodes) + new_needed > pool.max_nodes
                           or (ws_cap is not None and ws_nodes + new_needed > ws_cap)):
            for j in gang:
                _set_wait(j, "pool_full")
            out["waiting"] += 1
            continue
        if new_needed and not api_ready:
            for j in gang:
                _set_wait(j, "no_api_url")
            out["waiting"] += 1
            continue
        targets: list[ComputePoolNode] = []
        failed = False
        for _ in gang:
            if idle:
                targets.append(idle.pop(0))
                continue
            node = launch_node(db, pool, kc, job=gang[0])
            if node is None:
                failed = True
                break
            targets.append(node)
            out["launched"] += 1
        if failed:
            # Nodes already launched for this gang stay up unbound: the next tick reuses
            # them when they are idle, or the idle timer stops them.
            for j in gang:
                _set_wait(j, "cluster_error")
            out["waiting"] += 1
            continue
        for rank, (job, node) in enumerate(zip(gang, targets, strict=True)):
            if rank == 0 or len(gang) == 1:
                _bind(db, job, node)
                out["bound"] += 1
            else:
                node.job_id = job.id  # reserved until rank 0 reports its address
                node.project_id = pid
        u = project_usage(pid)
        usage[str(pid)] = qt.Usage(
            cpu=u.cpu + need.cpu * need.nodes, memory_gb=u.memory_gb + need.memory_gb * need.nodes,
            gpus=u.gpus + need.gpus * need.nodes, jobs=u.jobs + 1, nodes=u.nodes + need.nodes,
        )
    db.flush()
    return out


# ------------------------------------------------------------------ expire / scale down


def expire_waiting(db: Session, pool: ComputePool, now: datetime) -> int:
    from pycaret_server.agents import service as agent_svc
    from pycaret_server.db import TrainingJob
    from pycaret_server.dltrain import jobs as jobsvc

    n = 0
    limit = timedelta(seconds=int(pool.max_queue_seconds))
    for job in pool_jobs(db, pool.id):
        created = _aware(job.created_at) or now
        if now - created < limit:
            continue
        msg = f"no node of the pool was free within {int(pool.max_queue_seconds) // 60} minutes"
        if job.kind == jobsvc.KIND:
            tj = db.get(TrainingJob, str((job.payload or {}).get("training_job_id") or ""))
            if tj is not None and tj.status not in jobsvc.TERMINAL:
                jobsvc.finish_job(db, tj, "failed", "compute_pool_queue_timeout", msg)
            job.status = "cancelled"
        else:
            agent_svc.fail_job(db, job, "compute_pool_queue_timeout", msg)
        n += 1
    return n


def scale(db: Session, pool: ComputePool, kc: Any, now: datetime) -> dict[str, int]:
    out = {"stopped": 0, "warm": 0}
    nodes = active_nodes(db, pool.id)
    keep = int(pool.min_nodes) if pool.enabled else 0
    idle = [n for n in nodes if n.status == "idle" and not n.job_id]
    removable = max(0, len(nodes) - keep)
    for n in idle:
        if removable <= 0:
            break
        since = _aware(n.last_busy_at) or _aware(n.ready_at) or _aware(n.launched_at) or now
        if not pool.enabled or (now - since).total_seconds() >= int(pool.idle_seconds):
            stop_node(db, n, kc, "stopped", "idle" if pool.enabled else "pool turned off")
            removable -= 1
            out["stopped"] += 1
    if pool.enabled and _api_url():
        from pycaret_server.compute.service import cap

        ws_cap = cap(db, pool.workspace_id, "max_pool_nodes")
        current = len(active_nodes(db, pool.id))
        while current < min(int(pool.min_nodes), int(pool.max_nodes)):
            if ws_cap is not None and workspace_active_nodes(db, pool.workspace_id) >= ws_cap:
                break
            if launch_node(db, pool, kc) is None:
                break
            current += 1
            out["warm"] += 1
    db.flush()
    return out


def scale_down_now(db: Session, pool: ComputePool) -> int:
    """Stop every idle node of ``pool`` now (the admin's "scale down" button), down to ``min_nodes``."""
    from pycaret_server.compute.service import client_for

    cluster = db.get(ComputeCluster, pool.cluster_id)
    n = 0
    with client_for(cluster) as kc:
        nodes = active_nodes(db, pool.id)
        removable = max(0, len(nodes) - int(pool.min_nodes))
        for node in nodes:
            if removable <= 0:
                break
            if node.status == "idle" and not node.job_id:
                stop_node(db, node, kc, "stopped", "scaled down by an admin")
                removable -= 1
                n += 1
    db.commit()
    return n


# ------------------------------------------------------------------ the tick


def tick(db: Session, now: datetime | None = None) -> dict[str, Any]:
    """One pass over every pool. A failing pool never stops the others."""
    from pycaret_server.compute.service import client_for

    now = now or _now()
    out: dict[str, Any] = {"pools": 0, "errors": 0}
    pools = db.scalars(select(ComputePool).order_by(ComputePool.created_at)).all()
    for pool in pools:
        cluster = db.get(ComputeCluster, pool.cluster_id)
        if cluster is None:
            continue
        has_nodes = bool(active_nodes(db, pool.id))
        if not pool.enabled and not has_nodes:
            continue
        try:
            with client_for(cluster) as kc:
                part = reconcile(db, pool, kc, now)
                if pool.enabled:
                    part.update(schedule(db, pool, kc, now))
                    part["expired"] = expire_waiting(db, pool, now)
                part.update(scale(db, pool, kc, now))
            db.commit()
            out[pool.id] = part
            out["pools"] += 1
        except k8s.KubeError as exc:
            db.rollback()
            cluster = db.get(ComputeCluster, pool.cluster_id)
            if cluster is not None:
                cluster.status = "error"
                cluster.status_detail = f"{exc.reason}: {exc.message}"[:300]
            for j in pool_jobs(db, pool.id):
                _set_wait(j, "cluster_error")
            if pool.enabled:
                expire_waiting(db, pool, now)
            db.commit()
            out["errors"] += 1
        except Exception:  # noqa: BLE001 - logged; the next tick retries
            _log.exception("pool %s: scaler tick failed", pool.id)
            db.rollback()
            out["errors"] += 1
    return out


SCALER_JOB_ID = "system:compute-pool-scaler"


def run_tick() -> None:
    from pycaret_server.db import session as _sess
    from pycaret_server.scheduler_lock import may_run

    if not may_run(SCALER_JOB_ID):
        return
    try:
        with _sess.session_factory() as db:
            tick(db)
    except Exception:  # noqa: BLE001
        _log.exception("compute pool scaler failed")


def schedule_scaler() -> None:
    from apscheduler.triggers.interval import IntervalTrigger

    from pycaret_server.scheduler import get_scheduler

    get_scheduler().add_job(
        run_tick,
        IntervalTrigger(seconds=get_settings().k8s_scaler_interval_seconds),
        id=SCALER_JOB_ID,
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )
