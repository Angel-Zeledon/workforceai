"""Ready-to-apply manifests for one serving runtime (Kubernetes or Docker Compose).

``GET /serving-runtimes/{id}/manifests?format=kubernetes|compose`` returns these, built
from the runtime's settings (replicas, autoscaling, scale to zero, GPU, CPU / memory).
They are a starting point the operator applies with their own tooling; the Helm chart's
``serving.groups`` produces the same objects for a chart-managed install.

Kubernetes:

- ``Deployment`` + ``Service`` (port 8040) running ``pycaret-server serving-runtime
  --runtime-id <id>``; readiness ``/readyz``, liveness ``/healthz``;
- ``HorizontalPodAutoscaler`` (autoscaling/v2) on CPU, or on requests per second /
  p95 latency through a Prometheus adapter exposing ``mymlflow_serving_requests_per_second``
  and ``mymlflow_serving_p95_seconds`` as pod metrics;
- scale to zero: a KEDA ``ScaledObject`` (``minReplicaCount: 0``) on the request rate
  instead of the HPA. The first request after an idle period waits for a pod to start
  and load its models (cold start, typically 10-60 s), so the deployment should keep
  ``fallback_in_process`` on or callers should retry 503 answers.
"""

from __future__ import annotations

from typing import Any

import yaml

from pycaret_server.serving_ops.models import ServingRuntime

PORT = 8040
ENV_SECRET = "mymlflow-serving-env"
TOKEN_SECRET = "mymlflow-serving-token"


def k8s_name(rt: ServingRuntime) -> str:
    return f"serving-{rt.name}"[:63].rstrip("-")


def _resources(rt: ServingRuntime) -> dict[str, Any]:
    req: dict[str, Any] = {}
    lim: dict[str, Any] = {}
    if rt.cpu:
        req["cpu"] = str(rt.cpu)
        lim["cpu"] = str(rt.cpu)
    if rt.memory_mb:
        req["memory"] = f"{int(rt.memory_mb)}Mi"
        lim["memory"] = f"{int(rt.memory_mb)}Mi"
    if rt.gpu:
        lim["nvidia.com/gpu"] = int(rt.gpu_count or 1)
    out: dict[str, Any] = {}
    if req:
        out["requests"] = req
    if lim:
        out["limits"] = lim
    return out


def kubernetes(
    rt: ServingRuntime, *, image: str = "ghcr.io/mymlflow/api:latest", controller: bool = False
) -> str:
    name = k8s_name(rt)
    labels = {"app.kubernetes.io/name": "mymlflow", "app.kubernetes.io/component": name}
    container: dict[str, Any] = {
        "name": "serving",
        "image": image,
        "command": [
            "pycaret-server",
            "serving-runtime",
            "--runtime-id",
            rt.id,
            "--name",
            rt.name,
            "--port",
            str(PORT),
            "--max-models",
            str(rt.max_models),
        ],
        "ports": [{"name": "http", "containerPort": PORT}],
        "envFrom": [{"secretRef": {"name": ENV_SECRET}}],
        "env": [
            {
                "name": "PYCARET_SERVING_RUNTIME_TOKEN",
                "valueFrom": {"secretKeyRef": {"name": TOKEN_SECRET, "key": "token"}},
            }
        ],
        "readinessProbe": {"httpGet": {"path": "/readyz", "port": PORT}, "periodSeconds": 5},
        "livenessProbe": {
            "httpGet": {"path": "/healthz", "port": PORT},
            "periodSeconds": 15,
            "initialDelaySeconds": 20,
        },
    }
    res = _resources(rt)
    if res:
        container["resources"] = res
    pod_spec: dict[str, Any] = {"containers": [container]}
    if rt.gpu:
        pod_spec["tolerations"] = [
            {"key": "nvidia.com/gpu", "operator": "Exists", "effect": "NoSchedule"}
        ]
    deployment = {
        "apiVersion": "apps/v1",
        "kind": "Deployment",
        "metadata": {"name": name, "labels": labels},
        "spec": {
            "replicas": 0 if rt.scale_to_zero else int(rt.min_replicas),
            "selector": {"matchLabels": labels},
            "template": {
                "metadata": {
                    "labels": labels,
                    "annotations": {
                        "prometheus.io/scrape": "true",
                        "prometheus.io/port": str(PORT),
                        "prometheus.io/path": "/metrics",
                    },
                },
                "spec": pod_spec,
            },
        },
    }
    service = {
        "apiVersion": "v1",
        "kind": "Service",
        "metadata": {"name": name, "labels": labels},
        "spec": {"selector": labels, "ports": [{"name": "http", "port": PORT, "targetPort": PORT}]},
    }
    docs: list[dict[str, Any]] = [deployment, service]
    # ``controller``: the platform autoscaler (ops_fleet) owns the replica count, so no HPA /
    # ScaledObject is generated and the Deployment keeps 1 replica until the controller moves it.
    scaler = None if controller else _scaler(rt, name)
    if controller:
        deployment["spec"]["replicas"] = max(1, int(rt.min_replicas))
    if scaler is not None:
        docs.append(scaler)
    header = (
        f"# Serving runtime '{rt.name}' ({rt.id}).\n"
        f"# Needs the secret '{ENV_SECRET}' (database URL, storage settings, secrets key, the\n"
        f"# same values as the API) and '{TOKEN_SECRET}' (key 'token', the value of the API's\n"
        "# PYCARET_SERVING_RUNTIME_TOKEN). Point the API at it with\n"
        "# PYCARET_SERVING_RUNTIME_LAUNCHER=external and\n"
        f"# PYCARET_SERVING_RUNTIME_URL_TEMPLATE=http://serving-{{name}}:{PORT}\n"
    )
    if rt.scale_to_zero:
        header += (
            "# Scale to zero uses KEDA (keda.sh). The first request after an idle period waits\n"
            "# for a pod to start and load its models (cold start).\n"
        )
    return header + yaml.safe_dump_all(docs, sort_keys=False)


def _scaler(rt: ServingRuntime, name: str) -> dict[str, Any] | None:
    metric = rt.autoscale_metric or "none"
    target = rt.autoscale_target
    if rt.scale_to_zero:
        threshold = str(target if metric == "rps" and target else 1)
        return {
            "apiVersion": "keda.sh/v1alpha1",
            "kind": "ScaledObject",
            "metadata": {"name": name},
            "spec": {
                "scaleTargetRef": {"name": name},
                "minReplicaCount": 0,
                "maxReplicaCount": int(rt.max_replicas),
                "cooldownPeriod": 300,
                "triggers": [
                    {
                        "type": "prometheus",
                        "metadata": {
                            "serverAddress": "http://prometheus-server.monitoring.svc:80",
                            "query": f'sum(rate(mymlflow_serving_requests_total{{service="{name}"}}[1m]))',
                            "threshold": threshold,
                            "activationThreshold": "0",
                        },
                    }
                ],
            },
        }
    if metric == "none" or rt.max_replicas <= rt.min_replicas:
        return None
    if metric == "cpu":
        metrics = [
            {
                "type": "Resource",
                "resource": {
                    "name": "cpu",
                    "target": {"type": "Utilization", "averageUtilization": int(target or 70)},
                },
            }
        ]
    elif metric == "rps":
        metrics = [
            {
                "type": "Pods",
                "pods": {
                    "metric": {"name": "mymlflow_serving_requests_per_second"},
                    "target": {"type": "AverageValue", "averageValue": str(int(target or 20))},
                },
            }
        ]
    else:  # latency: p95 seconds per pod
        ms = float(target or 200)
        metrics = [
            {
                "type": "Pods",
                "pods": {
                    "metric": {"name": "mymlflow_serving_p95_seconds"},
                    "target": {"type": "AverageValue", "averageValue": f"{int(ms)}m"},
                },
            }
        ]
    return {
        "apiVersion": "autoscaling/v2",
        "kind": "HorizontalPodAutoscaler",
        "metadata": {"name": name},
        "spec": {
            "scaleTargetRef": {"apiVersion": "apps/v1", "kind": "Deployment", "name": name},
            "minReplicas": int(rt.min_replicas),
            "maxReplicas": int(rt.max_replicas),
            "metrics": metrics,
        },
    }


def compose(rt: ServingRuntime) -> str:
    """A service to add to ``docker-compose.prod.yml`` (uses its ``x-backend-env``)."""
    name = k8s_name(rt)
    deploy: dict[str, Any] = {"replicas": int(rt.min_replicas)}
    res = _resources(rt)
    limits: dict[str, Any] = {}
    if "limits" in res:
        if "cpu" in res["limits"]:
            limits["cpus"] = str(res["limits"]["cpu"])
        if "memory" in res["limits"]:
            limits["memory"] = f"{int(rt.memory_mb)}M"
    resources: dict[str, Any] = {}
    if limits:
        resources["limits"] = limits
    if rt.gpu:
        resources["reservations"] = {
            "devices": [
                {"driver": "nvidia", "count": int(rt.gpu_count or 1), "capabilities": ["gpu"]}
            ]
        }
    if resources:
        deploy["resources"] = resources
    service = {
        "image": "${PYCARET_API_IMAGE:-ghcr.io/mymlflow/api:latest}",
        "command": [
            "pycaret-server",
            "serving-runtime",
            "--runtime-id",
            rt.id,
            "--name",
            rt.name,
            "--port",
            str(PORT),
            "--max-models",
            str(rt.max_models),
        ],
        "environment": "*backend-env",
        "deploy": deploy,
        "healthcheck": {
            "test": ["CMD", "python", "-c", f"import urllib.request;urllib.request.urlopen('http://127.0.0.1:{PORT}/healthz')"],
            "interval": "15s",
            "timeout": "5s",
            "retries": 3,
        },
        "restart": "unless-stopped",
    }
    text = yaml.safe_dump({"services": {name: service}}, sort_keys=False)
    # YAML aliases cannot be produced by safe_dump: write the anchor reference by hand.
    text = text.replace("environment: '*backend-env'", "environment: *backend-env")
    header = (
        f"# Serving runtime '{rt.name}' ({rt.id}). Add under 'services:' of\n"
        "# infra/docker/docker-compose.prod.yml. Compose has no autoscaler: 'replicas' is\n"
        f"# fixed (this runtime allows up to {rt.max_replicas}); the API reaches it with\n"
        f"# PYCARET_SERVING_RUNTIME_URL_TEMPLATE=http://serving-{{name}}:{PORT}\n"
    )
    return header + text


def render(rt: ServingRuntime, fmt: str, *, controller: bool = False) -> str:
    return compose(rt) if fmt == "compose" else kubernetes(rt, controller=controller)
