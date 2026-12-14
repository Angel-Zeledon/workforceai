"""Azure ML managed online endpoint (azure-ai-ml, azure-identity, azure-mgmt-monitor; MIT).

Connection ``config``: ``{subscription_id, resource_group, workspace_name, instance_type?}``; stored
credentials ``{tenant_id, client_id, client_secret}`` (a service principal). Without them the
server's own Azure identity is used only when the operator turned that on.

One endpoint, one deployment per revision slot (``rev-3``), traffic by the endpoint's traffic map.
A deployment is created before it gets traffic; traffic is assigned once it is provisioned (the sync
completes a rollout that had to wait). Autoscaling is an Azure Monitor autoscale setting on CPU
utilisation; without a metric the deployment keeps ``min_replicas`` instances.
"""

from __future__ import annotations

from typing import Any

from pycaret_server.deploytargets.adapters import import_sdk, require_credentials_source
from pycaret_server.deploytargets.spec import (
    CheckResult,
    Seen,
    SlotSeen,
    SlotWanted,
    TargetError,
    Wanted,
    call_failed,
)

DEFAULT_INSTANCE = "Standard_DS3_v2"


def az_name(slot: str) -> str:
    """Deployment names are 3 to 32 characters: ``v3`` becomes ``rev-3``."""
    return f"rev-{slot[1:]}"


def slot_of(az: str) -> str:
    return f"v{az[4:]}"


def _not_found(exc: Exception) -> bool:
    return type(exc).__name__ == "ResourceNotFoundError" or "NotFound" in type(exc).__name__


class AzureMLAdapter:
    kind = "azureml"
    converges = True

    def __init__(self, config: dict[str, Any], secret: dict[str, Any]) -> None:
        require_credentials_source(config, secret)
        self.config = config
        self.secret = secret
        self._ml: Any = None
        self._monitor: Any = None

    def _credential(self) -> Any:
        ident = import_sdk("azureml", "azure.identity")
        if self.secret.get("client_secret"):
            return ident.ClientSecretCredential(
                tenant_id=self.secret["tenant_id"],
                client_id=self.secret["client_id"],
                client_secret=self.secret["client_secret"],
            )
        return ident.DefaultAzureCredential()

    @property
    def ml(self) -> Any:
        """The ``MLClient`` (replaced in tests)."""
        if self._ml is None:
            sdk = import_sdk("azureml", "azure.ai.ml")
            self._ml = sdk.MLClient(
                self._credential(),
                self.config["subscription_id"],
                self.config["resource_group"],
                self.config["workspace_name"],
            )
        return self._ml

    @property
    def monitor(self) -> Any:
        if self._monitor is None:
            mon = import_sdk("azureml", "azure.mgmt.monitor")
            self._monitor = mon.MonitorManagementClient(self._credential(), self.config["subscription_id"])
        return self._monitor

    def _entities(self) -> Any:
        return import_sdk("azureml", "azure.ai.ml.entities")

    # -------------------------------------------------------------- calls

    def check(self) -> CheckResult:
        try:
            ws = self.ml.workspaces.get(self.config["workspace_name"])
        except TargetError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise call_failed(exc) from exc
        return CheckResult(ok=True, detail=f"Azure ML {getattr(ws, 'location', '')}".strip(), identity=self.config["workspace_name"])

    def _deployment(self, wanted: Wanted, s: SlotWanted) -> Any:
        ent = self._entities()
        sp = s.spec
        env = ent.Environment(
            image=sp.image,
            inference_config={
                "liveness_route": {"port": sp.port, "path": sp.health_path},
                "readiness_route": {"port": sp.port, "path": sp.health_path},
                "scoring_route": {"port": sp.port, "path": sp.predict_path},
            },
        )
        return ent.ManagedOnlineDeployment(
            name=az_name(s.slot),
            endpoint_name=wanted.name,
            environment=env,
            environment_variables=dict(sp.env),
            instance_type=sp.instance_type or self.config.get("instance_type") or DEFAULT_INSTANCE,
            instance_count=max(1, wanted.autoscale["min_replicas"]),
        )

    def reconcile(self, wanted: Wanted, remote: dict[str, Any]) -> Seen:
        try:
            return self._reconcile(wanted, remote)
        except TargetError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise call_failed(exc) from exc

    def _reconcile(self, wanted: Wanted, remote: dict[str, Any]) -> Seen:
        ent = self._entities()
        ml = self.ml
        try:
            endpoint = ml.online_endpoints.get(name=wanted.name)
        except Exception as exc:  # noqa: BLE001
            if not _not_found(exc):
                raise
            endpoint = ml.online_endpoints.begin_create_or_update(
                ent.ManagedOnlineEndpoint(name=wanted.name, auth_mode="key")
            ).result()
        existing = {d.name for d in ml.online_deployments.list(endpoint_name=wanted.name)}
        for s in wanted.slots:
            if az_name(s.slot) not in existing:
                ml.online_deployments.begin_create_or_update(self._deployment(wanted, s)).result()
        new_remote = {
            "slots": [s.slot for s in wanted.slots],
            "traffic": {az_name(s.slot): s.percent for s in wanted.slots},
            "autoscale": wanted.autoscale,
            "autoscale_done": False,
        }
        return self._converge(wanted.name, new_remote, {az_name(s.slot) for s in wanted.slots})

    def _converge(self, name: str, remote: dict[str, Any], keep: set[str]) -> Seen:
        """Assign traffic once every wanted deployment is provisioned, then retire the others."""
        ml = self.ml
        traffic = remote.get("traffic") or {}
        deployments = {d.name: d for d in ml.online_deployments.list(endpoint_name=name)}
        ready = all(
            az in deployments and getattr(deployments[az], "provisioning_state", None) == "Succeeded" for az in keep
        )
        if ready:
            endpoint = ml.online_endpoints.get(name=name)
            if dict(endpoint.traffic or {}) != traffic:
                endpoint.traffic = dict(traffic)
                ml.online_endpoints.begin_create_or_update(endpoint).result()
            for az in set(deployments) - keep:
                ml.online_deployments.begin_delete(name=az, endpoint_name=name).result()
            if not remote.get("autoscale_done"):
                self._autoscale(name, traffic, remote.get("autoscale") or {})
                remote = {**remote, "autoscale_done": True}
        seen = self._observe(name, remote)
        return seen

    def observe(self, name: str, remote: dict[str, Any]) -> Seen:
        try:
            keep = {az_name(s) for s in remote.get("slots") or []}
            if keep and remote.get("traffic"):
                return self._converge(name, remote, keep)
            return self._observe(name, remote)
        except TargetError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise call_failed(exc) from exc

    def _observe(self, name: str, remote: dict[str, Any]) -> Seen:
        ml = self.ml
        try:
            ep = ml.online_endpoints.get(name=name)
        except Exception as exc:  # noqa: BLE001
            if _not_found(exc):
                return Seen("missing", remote=remote)
            raise
        traffic = dict(ep.traffic or {})
        slots: dict[str, SlotSeen] = {}
        worst = "ready"
        for d in ml.online_deployments.list(endpoint_name=name):
            prov = getattr(d, "provisioning_state", None) or ""
            state = {"Succeeded": "ready", "Failed": "failed", "Canceled": "failed"}.get(prov, "deploying")
            slots[slot_of(d.name)] = SlotSeen(
                slot_of(d.name), state, int(traffic.get(d.name, 0)), getattr(d, "instance_count", None), getattr(d, "instance_count", None)
            )
            if state == "failed":
                worst = "failed"
            elif state == "deploying" and worst != "failed":
                worst = "deploying"
        ep_state = getattr(ep, "provisioning_state", "") or ""
        if ep_state == "Failed":
            worst = "failed"
        elif ep_state not in ("Succeeded", "") and worst == "ready":
            worst = "deploying"
        if not slots:
            worst = "deploying"
        wanted_traffic = remote.get("traffic") or {}
        if worst == "ready" and wanted_traffic and {k: v for k, v in traffic.items() if v} != {
            k: v for k, v in wanted_traffic.items() if v
        }:
            worst = "deploying"
        return Seen(worst, url=getattr(ep, "scoring_uri", None), slots=slots, remote=remote)

    def _autoscale(self, name: str, traffic: dict[str, int], a: dict[str, Any]) -> None:
        cfg = self.config
        base = (
            f"/subscriptions/{cfg['subscription_id']}/resourceGroups/{cfg['resource_group']}"
            f"/providers/Microsoft.MachineLearningServices/workspaces/{cfg['workspace_name']}/onlineEndpoints/{name}"
        )
        location = getattr(self.ml.workspaces.get(cfg["workspace_name"]), "location", None) or cfg.get("location")
        for az, percent in traffic.items():
            setting = f"{name}-{az}-autoscale"
            if a.get("metric") != "cpu" or percent <= 0:
                try:
                    self.monitor.autoscale_settings.delete(cfg["resource_group"], setting)
                except Exception:  # noqa: BLE001 - none was set
                    pass
                continue
            uri = f"{base}/deployments/{az}"
            target = float(a["target"] or 70)

            def rule(direction: str, op: str, threshold: float) -> dict[str, Any]:
                return {
                    "metric_trigger": {
                        "metric_name": "CpuUtilizationPercentage",
                        "metric_resource_uri": uri,
                        "time_grain": "PT1M",
                        "statistic": "Average",
                        "time_window": "PT5M",
                        "time_aggregation": "Average",
                        "operator": op,
                        "threshold": threshold,
                    },
                    "scale_action": {"direction": direction, "type": "ChangeCount", "value": "1", "cooldown": "PT5M"},
                }

            self.monitor.autoscale_settings.create_or_update(
                cfg["resource_group"],
                setting,
                {
                    "location": location,
                    "enabled": True,
                    "target_resource_uri": uri,
                    "profiles": [
                        {
                            "name": "default",
                            "capacity": {
                                "minimum": str(max(1, a["min_replicas"])),
                                "maximum": str(a["max_replicas"]),
                                "default": str(max(1, a["min_replicas"])),
                            },
                            "rules": [
                                rule("Increase", "GreaterThan", target),
                                rule("Decrease", "LessThan", max(1.0, target / 2)),
                            ],
                        }
                    ],
                },
            )

    def teardown(self, name: str, remote: dict[str, Any]) -> None:
        try:
            for az in (remote.get("traffic") or {}):
                try:
                    self.monitor.autoscale_settings.delete(self.config["resource_group"], f"{name}-{az}-autoscale")
                except Exception:  # noqa: BLE001
                    pass
            try:
                self.ml.online_endpoints.begin_delete(name=name).result()
            except Exception as exc:  # noqa: BLE001
                if not _not_found(exc):
                    raise
        except TargetError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise call_failed(exc) from exc
