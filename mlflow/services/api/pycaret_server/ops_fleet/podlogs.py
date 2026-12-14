"""Pods and logs of the workloads the platform started on a cluster (read only).

Three scopes, each limited to pods that carry the workspace's own label (``mymlflow.io/workspace``),
so a request can never read a pod it did not start:

- ``runtime``: the pods of a serving runtime that runs on a compute pool;
- ``node``: the pod of a pool node (training / AutoML worker);
- ``notebook``: the pod of a notebook server started on a pool.

Logs are cut to the last ``tail`` lines and to a byte cap, and secrets that are commonly printed
(bearer tokens, passwords, URL credentials) are masked before they leave the API.
"""

from __future__ import annotations

import re
from typing import Any

from fastapi import status
from sqlalchemy.orm import Session

from pycaret_server.compute import k8s
from pycaret_server.compute.manifests import NODE_LABEL, WS_LABEL
from pycaret_server.compute.models import ComputeCluster, ComputePool, ComputePoolNode
from pycaret_server.config import get_settings
from pycaret_server.errors import ApiError

SCOPES = ("runtime", "node", "notebook")

_MASKS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"(?i)(authorization\s*[:=]\s*(?:bearer|basic)\s+)[^\s\"']+"), r"\1***"),
    (
        re.compile(
            r"(?i)\b((?:api[_-]?key|token|secret|password|passwd|pwd)\s*[:=]\s*)[^\s,;\"']+"
        ),
        r"\1***",
    ),
    (re.compile(r"(?i)(\b[a-z][a-z0-9+.-]*://[^\s:/@]+:)[^\s@/]+(@)"), r"\1***\2"),
    (re.compile(r"\bsk-[A-Za-z0-9_-]{16,}\b"), "sk-***"),
)


def redact(text: str) -> str:
    for pat, repl in _MASKS:
        text = pat.sub(repl, text)
    return text


def _not_found() -> ApiError:
    return ApiError(status.HTTP_404_NOT_FOUND, "fleet_pod_not_found", "pod not found")


def _unavailable(exc: k8s.KubeError) -> ApiError:
    return ApiError(
        status.HTTP_502_BAD_GATEWAY,
        "fleet_cluster_unreachable",
        "the cluster did not answer the pod request",
        reason=exc.reason,
        upstream_status=exc.status,
    )


def _cluster_of_pool(db: Session, pool_id: str | None, workspace_id: str) -> ComputeCluster:
    pool = db.get(ComputePool, pool_id) if pool_id else None
    cluster = db.get(ComputeCluster, pool.cluster_id) if pool is not None else None
    if pool is None or cluster is None or pool.workspace_id != workspace_id:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "fleet_not_on_a_cluster",
            "this workload does not run on a compute pool of the workspace",
        )
    return cluster


def pod_summary(pod: dict[str, Any]) -> dict[str, Any]:
    meta = pod.get("metadata") or {}
    st = pod.get("status") or {}
    cs = st.get("containerStatuses") or []
    containers = [
        c.get("name") for c in ((pod.get("spec") or {}).get("containers") or []) if c.get("name")
    ]
    waiting = next(
        (
            (c.get("state") or {}).get("waiting")
            for c in cs
            if (c.get("state") or {}).get("waiting")
        ),
        None,
    )
    return {
        "name": meta.get("name"),
        "phase": st.get("phase"),
        "ready": bool(cs) and all(c.get("ready") for c in cs),
        "restarts": sum(int(c.get("restartCount") or 0) for c in cs),
        "reason": (waiting or {}).get("reason") or st.get("reason"),
        "node": (pod.get("spec") or {}).get("nodeName"),
        "ip": st.get("podIP"),
        "started_at": st.get("startTime"),
        "containers": containers,
    }


def _owned(pod: dict[str, Any] | None, workspace_id: str) -> bool:
    labels = ((pod or {}).get("metadata") or {}).get("labels") or {}
    return labels.get(WS_LABEL) == workspace_id


class Target:
    """Where to read: an open client plus the pod names it may return."""

    def __init__(
        self, kc: Any, selector: str | None, names: list[str] | None, workspace_id: str
    ) -> None:
        self.kc, self.selector, self.names, self.ws = kc, selector, names, workspace_id

    def pods(self) -> list[dict[str, Any]]:
        try:
            if self.selector:
                found = self.kc.list("Pod", self.selector)
            else:
                found = [p for n in (self.names or []) if (p := self.kc.get("Pod", n)) is not None]
        except k8s.KubeError as exc:
            raise _unavailable(exc) from exc
        return [p for p in found if _owned(p, self.ws)]


def target_for(
    db: Session, workspace_id: str, scope: str, ident: str, *, open_client: Any
) -> Target:
    """Resolve a scope + id to a :class:`Target`. ``open_client(cluster)`` yields the (already opened) client."""
    if scope == "runtime":
        from pycaret_server.serving_ops.manifests import k8s_name
        from pycaret_server.serving_ops.models import ServingRuntime

        rt = db.get(ServingRuntime, ident)
        if rt is None or rt.workspace_id != workspace_id:
            raise ApiError(
                status.HTTP_404_NOT_FOUND, "serving_runtime_not_found", "serving runtime not found"
            )
        cluster = _cluster_of_pool(db, rt.compute_pool_id, workspace_id)
        return Target(
            open_client(cluster),
            f"app.kubernetes.io/component={k8s_name(rt)},{WS_LABEL}={workspace_id}",
            None,
            workspace_id,
        )
    if scope == "node":
        node = db.get(ComputePoolNode, ident)
        if node is None or node.workspace_id != workspace_id:
            raise _not_found()
        cluster = _cluster_of_pool(db, node.pool_id, workspace_id)
        return Target(
            open_client(cluster),
            f"{NODE_LABEL}={node.id},{WS_LABEL}={workspace_id}",
            None,
            workspace_id,
        )
    if scope == "notebook":
        from pycaret_server.compute.workloads import KubeNotebookLauncher

        parsed = KubeNotebookLauncher.parse(ident)
        if parsed is None:
            raise _not_found()
        pool_id, pod = parsed
        cluster = _cluster_of_pool(db, pool_id, workspace_id)
        return Target(open_client(cluster), None, [pod], workspace_id)
    raise ApiError(
        status.HTTP_422_UNPROCESSABLE_CONTENT,
        "fleet_pod_scope_invalid",
        "scope must be runtime, node or notebook",
        scope=scope,
    )


def read_logs(
    target: Target, pod: str, *, tail: int, container: str | None, previous: bool
) -> dict[str, Any]:
    s = get_settings()
    tail = max(1, min(int(tail), s.fleet_pod_log_max_lines))
    pods = {p["metadata"]["name"]: p for p in target.pods()}
    if pod not in pods:
        raise _not_found()
    containers = pod_summary(pods[pod])["containers"]
    if container and container not in containers:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "fleet_pod_container_invalid",
            "that container is not in the pod",
            container=container,
        )
    try:
        text = target.kc.pod_log(pod, tail=tail, container=container, previous=previous)
    except k8s.KubeError as exc:
        if exc.status == 400:  # no previous container / not started yet
            return {
                "pod": pod,
                "container": container,
                "previous": previous,
                "tail": tail,
                "lines": [],
                "truncated": False,
                "note": exc.message,
            }
        raise _unavailable(exc) from exc
    raw = text.encode("utf-8", "replace")
    truncated = len(raw) > s.fleet_pod_log_max_bytes
    if truncated:
        text = raw[-s.fleet_pod_log_max_bytes :].decode("utf-8", "replace")
    lines = redact(text).splitlines()[-tail:]
    return {
        "pod": pod,
        "container": container,
        "previous": previous,
        "tail": tail,
        "lines": lines,
        "truncated": truncated,
        "note": None,
    }
