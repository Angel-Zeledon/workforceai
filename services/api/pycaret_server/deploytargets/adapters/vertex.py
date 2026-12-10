"""Google Vertex AI endpoint (google-cloud-aiplatform, Apache-2.0).

Connection ``config``: ``{project, region, machine_type?}``; stored credentials
``{service_account_json}`` (Application Default Credentials of the server only when the operator
turned that on).

One Vertex endpoint named after the deployment; one deployed model per revision slot (display name
``v3``). A new slot is deployed with no traffic and traffic is then set to the wanted split; a slot
that no longer receives traffic and is not wanted is undeployed. Vertex needs at least one replica, so
scale to zero is refused. Autoscaling: replica range plus a CPU or accelerator-duty-cycle target.
"""

from __future__ import annotations

from typing import Any

from pycaret_server.deploytargets.adapters import import_sdk, require_credentials_source
from pycaret_server.deploytargets.adapters.cloudrun import google_credentials
from pycaret_server.deploytargets.spec import (
    CheckResult,
    Seen,
    SlotSeen,
    SlotWanted,
    TargetError,
    Wanted,
    call_failed,
)

DEFAULT_MACHINE = "n1-standard-4"


class VertexAdapter:
    kind = "vertex"
    converges = False

    def __init__(self, config: dict[str, Any], secret: dict[str, Any]) -> None:
        require_credentials_source(config, secret)
        self.config = config
        self.secret = secret
        self._ai: Any = None

    @property
    def ai(self) -> Any:
        """The initialised ``google.cloud.aiplatform`` module (replaced in tests)."""
        if self._ai is None:
            ai = import_sdk("vertex", "google.cloud.aiplatform")
            ai.init(
                project=self.config["project"],
                location=self.config["region"],
                credentials=google_credentials("vertex", self.secret),
            )
            self._ai = ai
        return self._ai

    def _endpoint(self, name: str, create: bool) -> Any:
        found = self.ai.Endpoint.list(filter=f'display_name="{name}"')
        if found:
            return found[0]
        return self.ai.Endpoint.create(display_name=name) if create else None

    def check(self) -> CheckResult:
        try:
            self.ai.Endpoint.list(order_by="create_time desc")
        except TargetError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise call_failed(exc) from exc
        return CheckResult(ok=True, detail=f"Vertex AI {self.config['region']}", identity=self.config["project"])

    def reconcile(self, wanted: Wanted, remote: dict[str, Any]) -> Seen:
        if wanted.autoscale["scale_to_zero"] or wanted.autoscale["min_replicas"] < 1:
            raise TargetError("target_autoscale_unsupported", "Vertex AI needs at least one replica", kind="vertex", field="scale_to_zero")
        try:
            return self._reconcile(wanted, remote)
        except TargetError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise call_failed(exc) from exc

    def _deploy(self, ep: Any, wanted: Wanted, s: SlotWanted, models: dict[str, str], first: bool) -> None:
        ai = self.ai
        sp = s.spec
        a = wanted.autoscale
        model = ai.Model.upload(
            display_name=f"{wanted.name}-{s.slot}",
            serving_container_image_uri=sp.image,
            serving_container_predict_route=sp.predict_path,
            serving_container_health_route=sp.health_path,
            serving_container_ports=[sp.port],
            serving_container_environment_variables=dict(sp.env),
            serving_container_args=list(sp.args) or None,
            sync=True,
        )
        models[s.slot] = model.resource_name
        kw: dict[str, Any] = {
            "endpoint": ep,
            "deployed_model_display_name": s.slot,
            "machine_type": sp.instance_type or self.config.get("machine_type") or DEFAULT_MACHINE,
            "min_replica_count": a["min_replicas"],
            "max_replica_count": a["max_replicas"],
            "traffic_percentage": 100 if first else 0,
            "sync": True,
        }
        if sp.gpu_count:
            kw["accelerator_type"] = sp.gpu_type or "NVIDIA_TESLA_T4"
            kw["accelerator_count"] = sp.gpu_count
        if a["metric"] == "cpu":
            kw["autoscaling_target_cpu_utilization"] = int(a["target"] or 60)
        elif a["metric"] == "gpu":
            kw["autoscaling_target_accelerator_duty_cycle"] = int(a["target"] or 60)
        model.deploy(**kw)

    def _reconcile(self, wanted: Wanted, remote: dict[str, Any]) -> Seen:
        ep = self._endpoint(wanted.name, create=True)
        models = dict(remote.get("models") or {})
        deployed = {d.display_name: d.id for d in ep.gca_resource.deployed_models}
        for s in wanted.slots:
            if s.slot not in deployed:
                self._deploy(ep, wanted, s, models, first=not deployed)
                ep = self._endpoint(wanted.name, create=False)
                deployed = {d.display_name: d.id for d in ep.gca_resource.deployed_models}
        split = {deployed[s.slot]: s.percent for s in wanted.slots if s.slot in deployed}
        if split and dict(ep.gca_resource.traffic_split) != split:
            ep.update(traffic_split=split)
        for slot, dm_id in list(deployed.items()):
            if slot not in {s.slot for s in wanted.slots}:
                ep.undeploy(deployed_model_id=dm_id, sync=True)
                res = models.pop(slot, None)
                if res:
                    try:
                        self.ai.Model(res).delete()
                    except Exception:  # noqa: BLE001 - still referenced or already gone
                        pass
        return self._observe(wanted.name, {"slots": [s.slot for s in wanted.slots], "models": models})

    def observe(self, name: str, remote: dict[str, Any]) -> Seen:
        try:
            return self._observe(name, remote)
        except TargetError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise call_failed(exc) from exc

    def _observe(self, name: str, remote: dict[str, Any]) -> Seen:
        ep = self._endpoint(name, create=False)
        if ep is None:
            return Seen("missing", remote=remote)
        split = dict(ep.gca_resource.traffic_split)
        slots: dict[str, SlotSeen] = {}
        for d in ep.gca_resource.deployed_models:
            dedicated = getattr(d, "dedicated_resources", None)
            slots[d.display_name] = SlotSeen(
                d.display_name,
                "ready",
                int(split.get(d.id, 0)),
                None,
                getattr(dedicated, "min_replica_count", None),
            )
        wanted_slots = remote.get("slots") or []
        state = "ready" if slots and all(s in slots for s in wanted_slots) else "deploying"
        region = self.config["region"]
        return Seen(
            state,
            url=f"https://{region}-aiplatform.googleapis.com/v1/{ep.resource_name}:predict",
            slots=slots,
            remote=remote,
        )

    def teardown(self, name: str, remote: dict[str, Any]) -> None:
        try:
            ep = self._endpoint(name, create=False)
            if ep is not None:
                ep.delete(force=True, sync=True)
            for res in (remote.get("models") or {}).values():
                try:
                    self.ai.Model(res).delete()
                except Exception:  # noqa: BLE001
                    pass
        except TargetError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise call_failed(exc) from exc
