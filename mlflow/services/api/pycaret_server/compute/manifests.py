"""Kubernetes objects the executor applies: pool nodes, notebook servers, serving runtimes.

Every object carries ``app.kubernetes.io/managed-by: mymlflow`` and ``mymlflow.io/*``
labels, so the scaler can list what it owns and nothing else. Secrets (agent token,
notebook keys) only travel in ``Secret`` objects, referenced by name from the pods.

Placement (:func:`placement`) is shared: the pool's node selector and tolerations, the
spot preset of the cloud, the GPU toleration and the priority class.
"""

from __future__ import annotations

import re
import secrets
from typing import Any

from pycaret_server.compute.models import ComputePool

MANAGED_BY = {"app.kubernetes.io/managed-by": "mymlflow"}
POOL_LABEL = "mymlflow.io/pool"
NODE_LABEL = "mymlflow.io/node"
WS_LABEL = "mymlflow.io/workspace"
KIND_LABEL = "mymlflow.io/kind"

#: Cloud presets for spot / preemptible nodes: node selector + toleration.
SPOT_PRESETS: dict[str, dict[str, Any]] = {
    "gke": {
        "node_selector": {"cloud.google.com/gke-spot": "true"},
        "tolerations": [{"key": "cloud.google.com/gke-spot", "operator": "Equal", "value": "true",
                         "effect": "NoSchedule"}],
    },
    "eks": {
        "node_selector": {"eks.amazonaws.com/capacityType": "SPOT"},
        "tolerations": [],
    },
    "aks": {
        "node_selector": {"kubernetes.azure.com/scalesetpriority": "spot"},
        "tolerations": [{"key": "kubernetes.azure.com/scalesetpriority", "operator": "Equal", "value": "spot",
                         "effect": "NoSchedule"}],
    },
    # Any cluster: tolerate a `mymlflow.io/spot` taint the operator puts on its spot nodes.
    "generic": {"node_selector": {}, "tolerations": [{"key": "mymlflow.io/spot", "operator": "Exists",
                                                      "effect": "NoSchedule"}]},
}

#: What a node's agent may run, by pool purpose (``MLFLOW_AGENT_CAPABILITIES``).
CAPABILITIES_BY_PURPOSE = {"training": "custom_train", "serving": "pkg_serve"}


def dns_name(prefix: str, ref: str, *, suffix: str | None = None) -> str:
    """A DNS-1123 label (<= 63 chars) from a prefix, an id and an optional random suffix."""
    base = re.sub(r"[^a-z0-9-]", "", f"{prefix}-{ref}".lower())[:50].strip("-")
    tail = suffix if suffix is not None else secrets.token_hex(3)
    return f"{base}-{tail}".strip("-")[:63]


def quantity_gi(gb: float) -> str:
    """Memory as a Kubernetes quantity (MiB precision)."""
    return f"{max(1, int(round(float(gb) * 1024)))}Mi"


def placement(pool: ComputePool) -> dict[str, Any]:
    """``nodeSelector`` / ``tolerations`` / ``priorityClassName`` for a pod of ``pool``."""
    selector: dict[str, str] = {str(k): str(v) for k, v in (pool.node_selector or {}).items()}
    tolerations: list[dict[str, Any]] = [dict(t) for t in (pool.tolerations or []) if isinstance(t, dict)]
    if pool.spot:
        preset = SPOT_PRESETS.get(pool.spot_provider or "generic", SPOT_PRESETS["generic"])
        selector.update(preset["node_selector"])
        tolerations.extend(preset["tolerations"])
    if pool.gpu_count:
        tolerations.append({"key": pool.gpu_resource or "nvidia.com/gpu", "operator": "Exists",
                            "effect": "NoSchedule"})
    out: dict[str, Any] = {}
    if selector:
        out["nodeSelector"] = selector
    if tolerations:
        seen: list[dict[str, Any]] = []
        for t in tolerations:
            if t not in seen:
                seen.append(t)
        out["tolerations"] = seen
    if pool.priority_class:
        out["priorityClassName"] = pool.priority_class
    return out


def resources(cpu: float, memory_gb: float, gpus: int, gpu_resource: str) -> dict[str, Any]:
    req = {"cpu": f"{float(cpu):g}", "memory": quantity_gi(memory_gb)}
    lim: dict[str, Any] = dict(req)
    if gpus:
        lim[gpu_resource or "nvidia.com/gpu"] = str(int(gpus))
    return {"requests": req, "limits": lim}


def node_labels(pool: ComputePool, node_id: str) -> dict[str, str]:
    return {**MANAGED_BY, POOL_LABEL: pool.id, NODE_LABEL: node_id, WS_LABEL: pool.workspace_id,
            KIND_LABEL: "pool-node"}


def capabilities(pool: ComputePool) -> str:
    caps = {CAPABILITIES_BY_PURPOSE[p] for p in (pool.purposes or []) if p in CAPABILITIES_BY_PURPOSE}
    return ",".join(sorted(caps))


def pool_node(
    pool: ComputePool,
    *,
    node_id: str,
    name: str,
    image: str,
    api_url: str,
    idle_exit_seconds: int,
) -> list[dict[str, Any]]:
    """``Secret`` (agent token placeholder) + ``Job`` running one compute agent.

    The token value is set by the caller in ``stringData`` of the returned Secret
    (``objs[0]["stringData"]["token"]``), so this function never sees it.
    """
    labels = node_labels(pool, node_id)
    secret_name = f"{name}-token"[:63]
    secret = {
        "apiVersion": "v1",
        "kind": "Secret",
        "metadata": {"name": secret_name, "labels": labels},
        "type": "Opaque",
        "stringData": {"token": ""},
    }
    env = [
        {"name": "MLFLOW_AGENT_URL", "value": api_url},
        {"name": "MLFLOW_AGENT_TOKEN", "valueFrom": {"secretKeyRef": {"name": secret_name, "key": "token"}}},
        {"name": "MLFLOW_AGENT_CAPABILITIES", "value": capabilities(pool)},
        {"name": "MLFLOW_AGENT_POOL_NODE", "value": "1"},
        {"name": "MLFLOW_AGENT_IDLE_EXIT_SECONDS", "value": str(int(idle_exit_seconds))},
        {"name": "MLFLOW_AGENT_ADVERTISE_ADDR", "valueFrom": {"fieldRef": {"fieldPath": "status.podIP"}}},
        {"name": "MLFLOW_AGENT_ENV_CACHE", "value": "/tmp/envs"},
        {"name": "HOME", "value": "/tmp"},
    ]
    container = {
        "name": "agent",
        "image": image,
        "args": ["agent"],
        "env": env,
        "resources": resources(pool.cpu, pool.memory_gb, pool.gpu_count, pool.gpu_resource),
        "securityContext": {
            "allowPrivilegeEscalation": False,
            "capabilities": {"drop": ["ALL"]},
            "readOnlyRootFilesystem": True,
        },
        "volumeMounts": [{"name": "tmp", "mountPath": "/tmp"}],
    }
    pod_spec: dict[str, Any] = {
        "restartPolicy": "Never",
        "automountServiceAccountToken": False,
        "enableServiceLinks": False,
        "terminationGracePeriodSeconds": int(pool.grace_seconds),
        "securityContext": {"runAsNonRoot": True, "runAsUser": 1000, "fsGroup": 100},
        "containers": [container],
        "volumes": [{"name": "tmp", "emptyDir": {}}],
        **placement(pool),
    }
    job = {
        "apiVersion": "batch/v1",
        "kind": "Job",
        "metadata": {"name": name, "labels": labels},
        "spec": {
            "backoffLimit": 0,
            "ttlSecondsAfterFinished": 600,
            "template": {"metadata": {"labels": labels}, "spec": pod_spec},
        },
    }
    return [secret, job]


def redacted(objs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The objects with every Secret value replaced (for previews and logs)."""
    out = []
    for o in objs:
        if o.get("kind") == "Secret":
            o = {**o, "stringData": {k: "<hidden>" for k in (o.get("stringData") or {})}}
        out.append(o)
    return out


# ------------------------------------------------------------------ notebook servers


def notebook_server(pool: ComputePool, spec: Any, *, storage_gi: int) -> list[dict[str, Any]]:
    """Secret + PVC + Pod + Service + NetworkPolicy for one notebook server on ``pool``.

    Built on :func:`pycaret_server.notebooks.runtime.kubernetes_manifests` (same hardening),
    placed on the pool and exposed to the API through a ClusterIP Service.
    """
    from pycaret_server.notebooks import runtime as rt

    pvc, pod, policy = rt.kubernetes_manifests(spec, namespace="")
    name = pod["metadata"]["name"]
    labels = {**MANAGED_BY, POOL_LABEL: pool.id, WS_LABEL: pool.workspace_id, KIND_LABEL: "notebook",
              **pod["metadata"]["labels"]}
    for obj in (pvc, pod, policy):
        obj["metadata"].pop("namespace", None)
    pvc["metadata"]["labels"] = {**pvc["metadata"].get("labels", {}), **MANAGED_BY, WS_LABEL: pool.workspace_id}
    pvc["spec"]["resources"]["requests"]["storage"] = f"{int(storage_gi)}Gi"
    pod["metadata"]["labels"] = labels
    pod["spec"].update(placement(pool))
    pod["spec"]["enableServiceLinks"] = False
    container = pod["spec"]["containers"][0]
    if spec.gpu:
        limits = container["resources"]["limits"]
        limits.pop("nvidia.com/gpu", None)
        limits[pool.gpu_resource or "nvidia.com/gpu"] = str(int(spec.gpu))
    secret = {
        "apiVersion": "v1",
        "kind": "Secret",
        "metadata": {"name": f"{name}-env"[:63], "labels": {**MANAGED_BY, WS_LABEL: pool.workspace_id}},
        "type": "Opaque",
        "stringData": {k: str(v) for k, v in dict(spec.env).items()},
    }
    service = {
        "apiVersion": "v1",
        "kind": "Service",
        "metadata": {"name": name, "labels": labels},
        "spec": {
            "type": "ClusterIP",
            "selector": {"mlfes/server": pod["metadata"]["labels"]["mlfes/server"]},
            "ports": [{"name": "http", "port": rt.INTERNAL_PORT, "targetPort": rt.INTERNAL_PORT}],
        },
    }
    policy["metadata"]["labels"] = {**MANAGED_BY, WS_LABEL: pool.workspace_id}
    return [secret, pvc, pod, service, policy]


# ------------------------------------------------------------------ serving runtimes


def serving_runtime(pool: ComputePool, rt: Any, *, image: str, controller: bool = False) -> list[dict[str, Any]]:
    """Deployment + Service (+ HPA) of a serving runtime, placed on ``pool``.

    The same objects as the operator manifests (``serving_ops.manifests.kubernetes``);
    a KEDA ScaledObject (scale to zero) is a custom resource and is left to the operator.
    """
    import yaml

    from pycaret_server.serving_ops import manifests as sm

    docs = [d for d in yaml.safe_load_all(sm.kubernetes(rt, image=image, controller=controller)) if isinstance(d, dict)]
    out: list[dict[str, Any]] = []
    for d in docs:
        if d.get("kind") not in ("Deployment", "Service", "HorizontalPodAutoscaler"):
            continue
        d["metadata"]["labels"] = {**(d["metadata"].get("labels") or {}), **MANAGED_BY,
                                   POOL_LABEL: pool.id, WS_LABEL: pool.workspace_id, KIND_LABEL: "serving"}
        if d["kind"] == "Deployment":
            tmpl_meta = d["spec"]["template"].setdefault("metadata", {})
            tmpl_meta["labels"] = {**(tmpl_meta.get("labels") or {}), **MANAGED_BY, POOL_LABEL: pool.id,
                                   WS_LABEL: pool.workspace_id, KIND_LABEL: "serving"}
            spec = d["spec"]["template"]["spec"]
            spec.pop("tolerations", None)
            spec.update(placement(pool))
            spec["automountServiceAccountToken"] = False
            if rt.scale_to_zero and d["spec"].get("replicas", 0) == 0:
                d["spec"]["replicas"] = 1  # without KEDA, keep one replica up
            if rt.gpu:
                res = spec["containers"][0].setdefault("resources", {}).setdefault("limits", {})
                res.pop("nvidia.com/gpu", None)
                res[pool.gpu_resource or "nvidia.com/gpu"] = int(rt.gpu_count or 1)
        out.append(d)
    return out
