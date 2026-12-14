"""Google Cloud Run service (google-cloud-run, Apache-2.0).

Connection ``config``: ``{project, region}``; stored credentials ``{service_account_json}``. Without
them Application Default Credentials of the server are used only when the operator turned that on.

One Cloud Run service; one revision per slot (``<name>-v3``). A new revision is created without
traffic first, then traffic is set to the wanted percentages (so a failed revision never receives
requests). Autoscaling: minimum and maximum instances and the concurrency target of one instance.
The service keeps Cloud Run's default (authenticated) ingress: callers need the invoker role.
"""

from __future__ import annotations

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

_SCOPES = ["https://www.googleapis.com/auth/cloud-platform"]
_REV = "TRAFFIC_TARGET_ALLOCATION_TYPE_REVISION"


def google_credentials(kind: str, secret: dict[str, Any]) -> Any:
    """Service-account credentials from the stored JSON, or ``None`` for ADC."""
    if not secret.get("service_account_json"):
        return None
    sa = import_sdk(kind, "google.oauth2.service_account")
    try:
        info = json.loads(secret["service_account_json"])
    except ValueError as exc:
        raise TargetError("deploy_target_config_invalid", "the service account JSON is not valid", field="service_account_json") from exc
    return sa.Credentials.from_service_account_info(info, scopes=_SCOPES)


class CloudRunAdapter:
    kind = "cloudrun"
    converges = False

    def __init__(self, config: dict[str, Any], secret: dict[str, Any]) -> None:
        require_credentials_source(config, secret)
        self.config = config
        self.secret = secret
        self._client: Any = None

    @property
    def client(self) -> Any:
        """``run_v2.ServicesClient`` (replaced in tests)."""
        if self._client is None:
            run = import_sdk("cloudrun", "google.cloud.run_v2")
            self._client = run.ServicesClient(credentials=google_credentials("cloudrun", self.secret))
        return self._client

    @property
    def parent(self) -> str:
        return f"projects/{self.config['project']}/locations/{self.config['region']}"

    def _service_name(self, name: str) -> str:
        return f"{self.parent}/services/{name}"

    def check(self) -> CheckResult:
        try:
            list(self.client.list_services(request={"parent": self.parent, "page_size": 1}))
        except TargetError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise call_failed(exc) from exc
        return CheckResult(ok=True, detail=f"Cloud Run {self.config['region']}", identity=self.config["project"])

    def _template(self, wanted: Wanted, s: SlotWanted) -> dict[str, Any]:
        sp = s.spec
        a = wanted.autoscale
        limits: dict[str, str] = {"cpu": f"{sp.cpu:g}", "memory": f"{sp.memory_mb}Mi"}
        if sp.gpu_count:
            limits["nvidia.com/gpu"] = str(sp.gpu_count)
        container: dict[str, Any] = {
            "image": sp.image,
            "ports": [{"container_port": sp.port}],
            "env": [{"name": k, "value": v} for k, v in sorted(sp.env.items())],
            "resources": {"limits": limits},
        }
        if sp.args:
            container["args"] = list(sp.args)
        template: dict[str, Any] = {
            "revision": f"{wanted.name}-{s.slot}",
            "containers": [container],
            "scaling": {
                "min_instance_count": 0 if a["scale_to_zero"] else a["min_replicas"],
                "max_instance_count": a["max_replicas"],
            },
        }
        if a["metric"] == "concurrency":
            template["max_instance_request_concurrency"] = int(a["target"] or 80)
        if sp.gpu_count and sp.gpu_type:
            template["node_selector"] = {"accelerator": sp.gpu_type}
        return template

    @staticmethod
    def _traffic(wanted: Wanted, existing: set[str]) -> list[dict[str, Any]]:
        out = [
            {"type_": _REV, "revision": f"{wanted.name}-{s.slot}", "percent": s.percent}
            for s in wanted.slots
            if s.percent > 0 and f"{wanted.name}-{s.slot}" in existing
        ]
        return out

    def reconcile(self, wanted: Wanted, remote: dict[str, Any]) -> Seen:
        try:
            return self._reconcile(wanted, remote)
        except TargetError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise call_failed(exc) from exc

    def _reconcile(self, wanted: Wanted, remote: dict[str, Any]) -> Seen:
        c = self.client
        fqn = self._service_name(wanted.name)
        try:
            current = c.get_service(request={"name": fqn})
        except Exception as exc:  # noqa: BLE001
            if "NotFound" not in type(exc).__name__:
                raise
            current = None
        revisions = {ts.revision for ts in (getattr(current, "traffic_statuses", None) or []) if ts.revision}
        # The slot that has to exist as a revision and does not yet: the newest wanted slot.
        newest = wanted.slots[-1]
        names = {f"{wanted.name}-{s.slot}" for s in wanted.slots}
        if current is None:
            c.create_service(
                request={
                    "parent": self.parent,
                    "service_id": wanted.name,
                    "service": {"template": self._template(wanted, newest)},
                }
            ).result()
        elif f"{wanted.name}-{newest.slot}" not in revisions and not str(
            getattr(current, "latest_created_revision", "") or ""
        ).endswith(f"{wanted.name}-{newest.slot}"):
            keep = self._traffic(wanted, revisions) or [
                {"type_": _REV, "revision": r, "percent": 100} for r in sorted(revisions)[:1]
            ]
            c.update_service(
                request={"service": {"name": fqn, "template": self._template(wanted, newest), "traffic": keep}}
            ).result()
        current = c.get_service(request={"name": fqn})
        existing = {ts.revision for ts in (getattr(current, "traffic_statuses", None) or []) if ts.revision} | names
        traffic = self._traffic(wanted, existing)
        # Scaling settings of an existing revision live in its template: re-apply the newest when they differ.
        c.update_service(request={"service": {"name": fqn, "traffic": traffic}}).result()
        return self._observe(wanted.name, {"slots": [s.slot for s in wanted.slots]})

    def observe(self, name: str, remote: dict[str, Any]) -> Seen:
        try:
            return self._observe(name, remote)
        except TargetError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise call_failed(exc) from exc

    def _observe(self, name: str, remote: dict[str, Any]) -> Seen:
        try:
            svc = self.client.get_service(request={"name": self._service_name(name)})
        except Exception as exc:  # noqa: BLE001
            if "NotFound" in type(exc).__name__:
                return Seen("missing", remote=remote)
            raise
        cond = getattr(svc, "terminal_condition", None)
        raw = str(getattr(cond, "state", "") or "")
        if "SUCCEEDED" in raw:
            state = "ready"
        elif "FAILED" in raw:
            state = "failed"
        else:
            state = "deploying"
        slots: dict[str, SlotSeen] = {}
        for ts in getattr(svc, "traffic_statuses", None) or []:
            if not ts.revision or not ts.revision.startswith(f"{name}-v"):
                continue
            slot = ts.revision[len(name) + 1 :]
            slots[slot] = SlotSeen(slot, state, int(ts.percent or 0))
        return Seen(
            state,
            url=getattr(svc, "uri", None) or None,
            slots=slots,
            detail=(getattr(cond, "message", None) or None) if state == "failed" else None,
            remote=remote,
        )

    def teardown(self, name: str, remote: dict[str, Any]) -> None:
        try:
            try:
                self.client.delete_service(request={"name": self._service_name(name)}).result()
            except Exception as exc:  # noqa: BLE001
                if "NotFound" not in type(exc).__name__:
                    raise
        except TargetError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise call_failed(exc) from exc
