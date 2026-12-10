"""AWS SageMaker real-time endpoint (boto3, Apache-2.0).

Connection ``config``: ``{region, execution_role_arn, instance_type?}``; stored credentials
``{access_key_id, secret_access_key, session_token?}``. Without stored credentials the server's own
AWS identity is used only when the operator turned that on.

One endpoint holds one *production variant* per revision slot (``v3``). Moving traffic between
slots is ``update_endpoint_weights_and_capacities`` (no new configuration); a new slot creates a
new immutable endpoint configuration and updates the endpoint. Superseded models and
configurations are deleted once the endpoint is back in service. Autoscaling is Application Auto
Scaling target tracking on each variant that gets traffic (requests per instance per minute, or CPU).
"""

from __future__ import annotations

import hashlib
import json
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

DEFAULT_INSTANCE = "ml.m5.large"
_DIM = "sagemaker:variant:DesiredInstanceCount"
_STATE = {
    "InService": "ready",
    "Creating": "deploying",
    "Updating": "deploying",
    "SystemUpdating": "deploying",
    "RollingBack": "deploying",
    "Deleting": "deploying",
    "Failed": "failed",
    "OutOfService": "failed",
    "UpdateRollbackFailed": "failed",
}


def _missing(exc: Exception) -> bool:
    return "Could not find" in str(exc) or "not found" in str(exc).lower()


def _quiet(fn: Any, **kw: Any) -> None:
    try:
        fn(**kw)
    except Exception:  # noqa: BLE001 - nothing there to remove
        pass


class SageMakerAdapter:
    kind = "sagemaker"
    converges = False

    def __init__(self, config: dict[str, Any], secret: dict[str, Any]) -> None:
        require_credentials_source(config, secret)
        self.config = config
        self.secret = secret
        self.region = config["region"]
        self._clients_obj: tuple[Any, Any, Any] | None = None

    def _clients(self) -> tuple[Any, Any, Any]:
        """``(sagemaker, application-autoscaling, sts)`` clients."""
        if self._clients_obj is None:
            boto3 = import_sdk("sagemaker", "boto3")
            kw: dict[str, Any] = {"region_name": self.region}
            if self.secret.get("access_key_id"):
                kw["aws_access_key_id"] = self.secret["access_key_id"]
                kw["aws_secret_access_key"] = self.secret["secret_access_key"]
                if self.secret.get("session_token"):
                    kw["aws_session_token"] = self.secret["session_token"]
            session = boto3.session.Session(**kw)
            self._clients_obj = (
                session.client("sagemaker"),
                session.client("application-autoscaling"),
                session.client("sts"),
            )
        return self._clients_obj

    # -------------------------------------------------------------- calls

    def check(self) -> CheckResult:
        try:
            sm, _aas, sts = self._clients()
            who = sts.get_caller_identity()
            sm.list_endpoints(MaxResults=1)
        except TargetError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise call_failed(exc) from exc
        return CheckResult(
            ok=True, detail=f"AWS {self.region}", identity=str(who.get("Arn") or who.get("Account") or "")
        )

    def _variant(self, wanted: Wanted, s: SlotWanted) -> dict[str, Any]:
        instance = s.spec.instance_type or self.config.get("instance_type") or DEFAULT_INSTANCE
        return {
            "VariantName": s.slot,
            "ModelName": f"{wanted.name}-{s.slot}",
            "InitialInstanceCount": max(1, wanted.autoscale["min_replicas"]),
            "InstanceType": instance,
            "InitialVariantWeight": float(s.percent),
        }

    def reconcile(self, wanted: Wanted, remote: dict[str, Any]) -> Seen:
        try:
            return self._reconcile(wanted, remote)
        except TargetError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise call_failed(exc) from exc

    def _reconcile(self, wanted: Wanted, remote: dict[str, Any]) -> Seen:
        sm, _aas, _sts = self._clients()
        role = self.config.get("execution_role_arn")
        if not role:
            raise TargetError(
                "deploy_target_config_invalid", "execution_role_arn is required", field="execution_role_arn"
            )
        old_slots = list(remote.get("slots") or [])
        for s in wanted.slots:
            model = f"{wanted.name}-{s.slot}"
            try:
                sm.describe_model(ModelName=model)
            except Exception as exc:  # noqa: BLE001
                if not _missing(exc):
                    raise
                sm.create_model(
                    ModelName=model,
                    ExecutionRoleArn=role,
                    PrimaryContainer={"Image": s.spec.image, "Environment": dict(s.spec.env)},
                )
        variants = [self._variant(wanted, s) for s in wanted.slots]
        structure = hashlib.sha256(
            json.dumps(
                [{k: v for k, v in x.items() if k != "InitialVariantWeight"} for x in variants], sort_keys=True
            ).encode()
        ).hexdigest()[:10]
        keep = {s.slot for s in wanted.slots}
        stale_models = [f"{wanted.name}-{x}" for x in old_slots if x not in keep]
        stale_configs: list[str] = list(remote.get("stale_configs") or [])
        endpoint = None
        try:
            endpoint = sm.describe_endpoint(EndpointName=wanted.name)
        except Exception as exc:  # noqa: BLE001
            if not _missing(exc):
                raise
        new_remote: dict[str, Any] = {
            "slots": [s.slot for s in wanted.slots],
            "structure": structure,
            "region": self.region,
        }
        if endpoint is not None and remote.get("structure") == structure and remote.get("config"):
            sm.update_endpoint_weights_and_capacities(
                EndpointName=wanted.name,
                DesiredWeightsAndCapacities=[
                    {"VariantName": v["VariantName"], "DesiredWeight": v["InitialVariantWeight"]} for v in variants
                ],
            )
            new_remote["config"] = remote["config"]
        else:
            digest = hashlib.sha256(json.dumps(variants, sort_keys=True).encode()).hexdigest()[:10]
            cfg_name = f"{wanted.name}-{digest}"
            try:
                sm.create_endpoint_config(EndpointConfigName=cfg_name, ProductionVariants=variants)
            except Exception as exc:  # noqa: BLE001
                if "already exist" not in str(exc).lower():
                    raise
            if endpoint is None:
                sm.create_endpoint(EndpointName=wanted.name, EndpointConfigName=cfg_name)
            else:
                sm.update_endpoint(EndpointName=wanted.name, EndpointConfigName=cfg_name)
                if remote.get("config") and remote["config"] != cfg_name:
                    stale_configs.append(remote["config"])
            new_remote["config"] = cfg_name
        new_remote["stale_models"] = sorted(set((remote.get("stale_models") or []) + stale_models))
        new_remote["stale_configs"] = sorted(set(stale_configs))
        new_remote["autoscale_pending"] = True
        new_remote["autoscale"] = wanted.autoscale
        new_remote["traffic"] = {s.slot: s.percent for s in wanted.slots}
        return self._observe(wanted.name, new_remote)

    def observe(self, name: str, remote: dict[str, Any]) -> Seen:
        try:
            return self._observe(name, remote)
        except TargetError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise call_failed(exc) from exc

    def _observe(self, name: str, remote: dict[str, Any]) -> Seen:
        sm, aas, _sts = self._clients()
        try:
            ep = sm.describe_endpoint(EndpointName=name)
        except Exception as exc:  # noqa: BLE001
            if _missing(exc):
                return Seen("missing", remote=remote)
            raise
        state = _STATE.get(ep.get("EndpointStatus", ""), "deploying")
        variants = ep.get("ProductionVariants") or []
        total = sum(float(v.get("CurrentWeight") or 0) for v in variants) or 1.0
        slots = {
            v["VariantName"]: SlotSeen(
                v["VariantName"],
                state,
                round(100 * float(v.get("CurrentWeight") or 0) / total),
                int(v.get("CurrentInstanceCount") or 0),
                int(v.get("DesiredInstanceCount") or 0),
            )
            for v in variants
        }
        out = dict(remote)
        if state == "ready":
            if out.get("autoscale_pending") and out.get("autoscale") is not None:
                self._autoscale(aas, name, out.get("traffic") or {}, out["autoscale"])
                out["autoscale_pending"] = False
            for model in out.get("stale_models") or []:
                _quiet(sm.delete_model, ModelName=model)
            for cfg in out.get("stale_configs") or []:
                _quiet(sm.delete_endpoint_config, EndpointConfigName=cfg)
            out["stale_models"], out["stale_configs"] = [], []
        return Seen(
            state,
            url=f"https://runtime.sagemaker.{self.region}.amazonaws.com/endpoints/{name}/invocations",
            slots=slots,
            detail=(ep.get("FailureReason") or None) if state == "failed" else None,
            remote=out,
        )

    def _autoscale(self, aas: Any, name: str, traffic: dict[str, int], a: dict[str, Any]) -> None:
        for slot, percent in traffic.items():
            rid = f"endpoint/{name}/variant/{slot}"
            policy = f"{name}-{slot}-scale"
            if a["metric"] == "none" or percent <= 0:
                _quiet(
                    aas.delete_scaling_policy,
                    PolicyName=policy,
                    ServiceNamespace="sagemaker",
                    ResourceId=rid,
                    ScalableDimension=_DIM,
                )
                _quiet(
                    aas.deregister_scalable_target,
                    ServiceNamespace="sagemaker",
                    ResourceId=rid,
                    ScalableDimension=_DIM,
                )
                continue
            aas.register_scalable_target(
                ServiceNamespace="sagemaker",
                ResourceId=rid,
                ScalableDimension=_DIM,
                MinCapacity=max(1, a["min_replicas"]),
                MaxCapacity=a["max_replicas"],
            )
            if a["metric"] == "rps":
                metric: dict[str, Any] = {
                    "PredefinedMetricSpecification": {"PredefinedMetricType": "SageMakerVariantInvocationsPerInstance"}
                }
                target = float(a["target"]) * 60.0  # the metric counts invocations per minute
            else:
                metric = {
                    "CustomizedMetricSpecification": {
                        "MetricName": "CPUUtilization",
                        "Namespace": "/aws/sagemaker/Endpoints",
                        "Dimensions": [
                            {"Name": "EndpointName", "Value": name},
                            {"Name": "VariantName", "Value": slot},
                        ],
                        "Statistic": "Average",
                        "Unit": "Percent",
                    }
                }
                target = float(a["target"])
            aas.put_scaling_policy(
                PolicyName=policy,
                ServiceNamespace="sagemaker",
                ResourceId=rid,
                ScalableDimension=_DIM,
                PolicyType="TargetTrackingScaling",
                TargetTrackingScalingPolicyConfiguration={
                    "TargetValue": target,
                    "ScaleInCooldown": 300,
                    "ScaleOutCooldown": 60,
                    **metric,
                },
            )

    def teardown(self, name: str, remote: dict[str, Any]) -> None:
        try:
            sm, aas, _sts = self._clients()
            for slot in remote.get("slots") or []:
                rid = f"endpoint/{name}/variant/{slot}"
                _quiet(
                    aas.delete_scaling_policy,
                    PolicyName=f"{name}-{slot}-scale",
                    ServiceNamespace="sagemaker",
                    ResourceId=rid,
                    ScalableDimension=_DIM,
                )
                _quiet(
                    aas.deregister_scalable_target,
                    ServiceNamespace="sagemaker",
                    ResourceId=rid,
                    ScalableDimension=_DIM,
                )
            try:
                sm.delete_endpoint(EndpointName=name)
            except Exception as exc:  # noqa: BLE001
                if not _missing(exc):
                    raise
            for cfg in {remote.get("config"), *(remote.get("stale_configs") or [])} - {None}:
                _quiet(sm.delete_endpoint_config, EndpointConfigName=cfg)
            for slot in remote.get("slots") or []:
                _quiet(sm.delete_model, ModelName=f"{name}-{slot}")
            for model in remote.get("stale_models") or []:
                _quiet(sm.delete_model, ModelName=model)
        except TargetError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise call_failed(exc) from exc
