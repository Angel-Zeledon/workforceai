"""Kubernetes: plain Deployments (blue/green by Service selector) or KServe (native canary).

Connection ``config``: ``{api_server, namespace, mode: deployment|kserve, ca_cert?}``; stored
credentials ``{token}`` (a service account token). With ``PYCARET_DEPLOY_TARGET_AMBIENT_CREDENTIALS``
on and no stored credentials, the server's in-cluster identity is used. Kubeconfig files are not
accepted: they can name local files and run programs.

``deployment`` mode keeps one Deployment per revision slot (``<name>-v3``), one Service that selects
the slot with all the traffic and one HorizontalPodAutoscaler per slot that receives traffic. The
standby revision stays at one replica so a rollback needs no cold start. A Service switch happens
only once the new slot is ready (the next sync completes a switch that had to wait).
Partial splits need KServe; plain mode refuses them with ``deploy_target_split_unsupported``.

``kserve`` mode applies one ``InferenceService``; a percentage below 100 is its
``canaryTrafficPercent`` (KServe keeps the previous rollout and routes the rest to it).
"""

from __future__ import annotations

import os
import tempfile
from typing import Any

from pycaret_server.deploytargets.adapters import import_sdk, require_credentials_source
from pycaret_server.deploytargets.spec import (
    CheckResult,
    RevisionSpec,
    Seen,
    SlotSeen,
    SlotWanted,
    TargetError,
    Wanted,
    call_failed,
)

FIELD_MANAGER = "mymlflow"
SLOT_LABEL = "mymlflow.io/slot"
APP_LABEL = "mymlflow.io/deployment"
GPU_RESOURCE = "nvidia.com/gpu"


class _Api:
    """The few calls of the dynamic client the adapter needs (replaced in tests)."""

    def __init__(self, config: dict[str, Any], secret: dict[str, Any]) -> None:
        import_sdk("kubernetes", "kubernetes")  # names the extra when it is missing
        from kubernetes import client as k8s_client
        from kubernetes import config as k8s_config
        from kubernetes import dynamic

        cfg = k8s_client.Configuration()
        self._tmp: str | None = None
        if secret.get("token"):
            cfg.host = config["api_server"]
            cfg.api_key = {"authorization": f"Bearer {secret['token']}"}
            ca = config.get("ca_cert")
            if ca:
                fd, path = tempfile.mkstemp(suffix=".crt")
                with os.fdopen(fd, "w") as fh:
                    fh.write(ca)
                cfg.ssl_ca_cert = path
                self._tmp = path
        else:
            k8s_config.load_incluster_config(client_configuration=cfg)
        self._client = dynamic.DynamicClient(k8s_client.ApiClient(cfg))

    def _res(self, api_version: str, kind: str) -> Any:
        return self._client.resources.get(api_version=api_version, kind=kind)

    def version(self) -> str:
        return str(self._client.version["kubernetes"]["gitVersion"])

    def apply(self, api_version: str, kind: str, body: dict[str, Any], namespace: str) -> None:
        self._client.server_side_apply(
            self._res(api_version, kind),
            body=body,
            name=body["metadata"]["name"],
            namespace=namespace,
            force_conflicts=True,
            field_manager=FIELD_MANAGER,
        )

    def get(self, api_version: str, kind: str, name: str, namespace: str | None) -> dict[str, Any] | None:
        try:
            return self._client.get(self._res(api_version, kind), name=name, namespace=namespace).to_dict()
        except Exception as exc:  # noqa: BLE001 - NotFoundError of the SDK
            if type(exc).__name__ == "NotFoundError":
                return None
            raise

    def delete(self, api_version: str, kind: str, name: str, namespace: str) -> None:
        try:
            self._client.delete(self._res(api_version, kind), name=name, namespace=namespace)
        except Exception as exc:  # noqa: BLE001
            if type(exc).__name__ != "NotFoundError":
                raise

    def close(self) -> None:
        if self._tmp:
            try:
                os.unlink(self._tmp)
            except OSError:
                pass


def _container(spec: RevisionSpec, name: str) -> dict[str, Any]:
    limits: dict[str, Any] = {"cpu": str(spec.cpu), "memory": f"{spec.memory_mb}Mi"}
    if spec.gpu_count:
        limits[GPU_RESOURCE] = spec.gpu_count
    out: dict[str, Any] = {
        "name": name,
        "image": spec.image,
        "ports": [{"containerPort": spec.port, "protocol": "TCP"}],
        "env": [{"name": k, "value": v} for k, v in sorted(spec.env.items())],
        "resources": {"requests": {"cpu": str(spec.cpu), "memory": f"{spec.memory_mb}Mi"}, "limits": limits},
        "readinessProbe": {"httpGet": {"path": spec.health_path, "port": spec.port}, "periodSeconds": 5},
    }
    if spec.args:
        out["args"] = list(spec.args)
    return out


def _pod_extras(spec: RevisionSpec) -> dict[str, Any]:
    extra: dict[str, Any] = {}
    if spec.node_selector:
        extra["nodeSelector"] = dict(spec.node_selector)
    if spec.gpu_count:
        extra["tolerations"] = [{"key": GPU_RESOURCE, "operator": "Exists", "effect": "NoSchedule"}]
    return extra


class KubernetesAdapter:
    kind = "kubernetes"
    #: Sync re-runs ``reconcile`` while a traffic switch is waiting for readiness.
    converges = True

    def __init__(self, config: dict[str, Any], secret: dict[str, Any]) -> None:
        require_credentials_source(config, secret)
        self.config = config
        self.secret = secret
        self.ns = config.get("namespace") or "default"
        self.mode = config.get("mode") or "deployment"
        self._api_obj: Any = None

    @property
    def api(self) -> Any:
        if self._api_obj is None:
            self._api_obj = _Api(self.config, self.secret)
        return self._api_obj

    # -------------------------------------------------------------- calls

    def check(self) -> CheckResult:
        try:
            version = self.api.version()
            if self.mode == "kserve":
                self.api.get("apiextensions.k8s.io/v1", "CustomResourceDefinition", "inferenceservices.serving.kserve.io", None)
        except TargetError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise call_failed(exc) from exc
        return CheckResult(ok=True, detail=f"Kubernetes {version}", identity=self.ns)

    def apply_documents(self, docs: list[dict[str, Any]]) -> list[str]:
        """Server-side apply of ready-made manifests (a serving runtime's Deployment, Service, scaler)."""
        applied: list[str] = []
        try:
            for doc in docs:
                self.api.apply(doc["apiVersion"], doc["kind"], doc, self.ns)
                applied.append(f"{doc['kind']}/{doc['metadata']['name']}")
        except Exception as exc:  # noqa: BLE001
            raise call_failed(exc) from exc
        return applied

    def reconcile(self, wanted: Wanted, remote: dict[str, Any]) -> Seen:
        try:
            if self.mode == "kserve":
                return self._reconcile_kserve(wanted)
            return self._reconcile_plain(wanted)
        except TargetError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise call_failed(exc) from exc

    def observe(self, name: str, remote: dict[str, Any]) -> Seen:
        try:
            if self.mode == "kserve":
                return self._observe_kserve(name)
            return self._observe_plain(name, remote)
        except TargetError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise call_failed(exc) from exc

    def teardown(self, name: str, remote: dict[str, Any]) -> None:
        try:
            if self.mode == "kserve":
                self.api.delete("serving.kserve.io/v1beta1", "InferenceService", name, self.ns)
                return
            for slot in remote.get("slots") or []:
                self.api.delete("autoscaling/v2", "HorizontalPodAutoscaler", f"{name}-{slot}", self.ns)
                self.api.delete("apps/v1", "Deployment", f"{name}-{slot}", self.ns)
            self.api.delete("v1", "Service", name, self.ns)
        except Exception as exc:  # noqa: BLE001
            raise call_failed(exc) from exc

    # -------------------------------------------------------------- plain mode

    def _deployment(self, wanted: Wanted, s: SlotWanted, replicas: int) -> dict[str, Any]:
        name = f"{wanted.name}-{s.slot}"
        labels = {APP_LABEL: wanted.name, SLOT_LABEL: s.slot, **s.spec.labels}
        return {
            "apiVersion": "apps/v1",
            "kind": "Deployment",
            "metadata": {"name": name, "labels": labels},
            "spec": {
                "replicas": replicas,
                "selector": {"matchLabels": {APP_LABEL: wanted.name, SLOT_LABEL: s.slot}},
                "template": {
                    "metadata": {"labels": labels},
                    "spec": {"containers": [_container(s.spec, "model")], **_pod_extras(s.spec)},
                },
            },
        }

    def _hpa(self, wanted: Wanted, s: SlotWanted) -> dict[str, Any] | None:
        a = wanted.autoscale
        if a["metric"] != "cpu" or a["max_replicas"] <= a["min_replicas"]:
            return None
        name = f"{wanted.name}-{s.slot}"
        return {
            "apiVersion": "autoscaling/v2",
            "kind": "HorizontalPodAutoscaler",
            "metadata": {"name": name},
            "spec": {
                "scaleTargetRef": {"apiVersion": "apps/v1", "kind": "Deployment", "name": name},
                "minReplicas": a["min_replicas"],
                "maxReplicas": a["max_replicas"],
                "metrics": [
                    {
                        "type": "Resource",
                        "resource": {"name": "cpu", "target": {"type": "Utilization", "averageUtilization": int(a["target"] or 70)}},
                    }
                ],
            },
        }

    def _slot_ready(self, name: str, slot: str) -> bool:
        dep = self.api.get("apps/v1", "Deployment", f"{name}-{slot}", self.ns)
        st = (dep or {}).get("status") or {}
        want = ((dep or {}).get("spec") or {}).get("replicas") or 1
        return int(st.get("readyReplicas") or 0) >= min(1, int(want)) and int(st.get("readyReplicas") or 0) > 0

    def _reconcile_plain(self, wanted: Wanted) -> Seen:
        full = [s for s in wanted.slots if s.percent == 100]
        if len(full) != 1 and any(0 < s.percent < 100 for s in wanted.slots):
            raise TargetError(
                "deploy_target_split_unsupported",
                "plain Kubernetes switches all traffic at once",
                kind="kubernetes",
            )
        a = wanted.autoscale
        for s in wanted.slots:
            replicas = max(1, a["min_replicas"]) if s.percent > 0 else 1
            self.api.apply("apps/v1", "Deployment", self._deployment(wanted, s, replicas), self.ns)
            hpa = self._hpa(wanted, s) if s.percent > 0 else None
            if hpa is not None:
                self.api.apply("autoscaling/v2", "HorizontalPodAutoscaler", hpa, self.ns)
            else:
                self.api.delete("autoscaling/v2", "HorizontalPodAutoscaler", f"{wanted.name}-{s.slot}", self.ns)
        target = full[0] if full else max(wanted.slots, key=lambda x: x.percent)
        current = self.api.get("v1", "Service", wanted.name, self.ns)
        cur_slot = (((current or {}).get("spec") or {}).get("selector") or {}).get(SLOT_LABEL)
        slot = target.slot
        if cur_slot and cur_slot != slot and not self._slot_ready(wanted.name, slot):
            slot = cur_slot  # wait: the next sync switches once the new slot answers
        svc = {
            "apiVersion": "v1",
            "kind": "Service",
            "metadata": {"name": wanted.name, "labels": {APP_LABEL: wanted.name}},
            "spec": {
                "selector": {APP_LABEL: wanted.name, SLOT_LABEL: slot},
                "ports": [{"name": "http", "port": 80, "targetPort": target.spec.port}],
            },
        }
        self.api.apply("v1", "Service", svc, self.ns)
        seen = self._observe_plain(wanted.name, {"slots": [s.slot for s in wanted.slots], "serving_slot": slot})
        seen.remote = {"slots": [s.slot for s in wanted.slots], "serving_slot": slot}
        if slot != target.slot and seen.state == "ready":
            seen.state = "deploying"
            seen.detail = "waiting for the new revision to be ready before switching traffic"
        return seen

    def _observe_plain(self, name: str, remote: dict[str, Any]) -> Seen:
        slots: dict[str, SlotSeen] = {}
        svc = self.api.get("v1", "Service", name, self.ns)
        serving = (((svc or {}).get("spec") or {}).get("selector") or {}).get(SLOT_LABEL)
        for slot in remote.get("slots") or ([serving] if serving else []):
            dep = self.api.get("apps/v1", "Deployment", f"{name}-{slot}", self.ns)
            if dep is None:
                slots[slot] = SlotSeen(slot, "missing")
                continue
            st = dep.get("status") or {}
            want = int((dep.get("spec") or {}).get("replicas") or 0)
            ready = int(st.get("readyReplicas") or 0)
            failed = any(
                c.get("type") == "Progressing" and c.get("status") == "False" for c in (st.get("conditions") or [])
            )
            state = "failed" if failed else ("ready" if want and ready >= 1 else "deploying")
            slots[slot] = SlotSeen(
                slot, state, 100 if slot == serving else 0, ready, want,
                next((c.get("message") for c in (st.get("conditions") or []) if failed and c.get("message")), None),
            )
        if svc is None:
            return Seen("missing", slots=slots)
        live = slots.get(serving) if serving else None
        state = live.state if live is not None else "deploying"
        return Seen(
            state,
            url=f"http://{name}.{self.ns}.svc.cluster.local",
            slots=slots,
            detail=live.detail if live is not None else None,
            remote={"slots": list(slots), "serving_slot": serving},
        )

    # -------------------------------------------------------------- KServe

    def _reconcile_kserve(self, wanted: Wanted) -> Seen:
        head = max(wanted.slots, key=lambda s: int(s.slot[1:]) if s.slot[1:].isdigit() else 0)
        a = wanted.autoscale
        predictor: dict[str, Any] = {
            "minReplicas": a["min_replicas"],
            "maxReplicas": a["max_replicas"],
            "containers": [_container(head.spec, "kserve-container")],
            **_pod_extras(head.spec),
        }
        if a["metric"] != "none":
            predictor["scaleMetric"] = {"cpu": "cpu", "rps": "rps", "concurrency": "concurrency"}[a["metric"]]
            predictor["scaleTarget"] = int(a["target"] or 1)
        if head.percent < 100 and len(wanted.slots) > 1:
            predictor["canaryTrafficPercent"] = head.percent
        body = {
            "apiVersion": "serving.kserve.io/v1beta1",
            "kind": "InferenceService",
            "metadata": {"name": wanted.name, "labels": {APP_LABEL: wanted.name, SLOT_LABEL: head.slot}},
            "spec": {"predictor": predictor},
        }
        self.api.apply("serving.kserve.io/v1beta1", "InferenceService", body, self.ns)
        seen = self._observe_kserve(wanted.name)
        seen.remote = {"slots": [s.slot for s in wanted.slots], "head": head.slot}
        return seen

    def _observe_kserve(self, name: str) -> Seen:
        obj = self.api.get("serving.kserve.io/v1beta1", "InferenceService", name, self.ns)
        if obj is None:
            return Seen("missing")
        status = obj.get("status") or {}
        conds = {c.get("type"): c for c in (status.get("conditions") or [])}
        ready = conds.get("Ready") or {}
        if ready.get("status") == "True":
            state = "ready"
        elif ready.get("status") == "False" and ready.get("reason") not in (None, "", "Unknown"):
            state = "failed"
        else:
            state = "deploying"
        canary = (((obj.get("spec") or {}).get("predictor") or {}).get("canaryTrafficPercent"))
        slot = (obj.get("metadata", {}).get("labels") or {}).get(SLOT_LABEL, "v1")
        slots = {slot: SlotSeen(slot, state, int(canary) if canary is not None else 100, detail=ready.get("message"))}
        return Seen(state, url=status.get("url"), slots=slots, detail=ready.get("message"), remote={"head": slot})
