"""A fake deploy-target adapter: the target is a dict, every call is recorded (no SDK, no network)."""

from __future__ import annotations

from typing import Any

from pycaret_server.deploytargets.spec import CheckResult, Seen, SlotSeen, TargetError, Wanted

STORE: dict[str, dict[str, Any]] = {}
CALLS: list[tuple[str, str]] = []
#: Test switches: ``fail`` raises on the next reconcile; ``state`` is what the target reports.
SWITCH: dict[str, Any] = {"fail": None, "state": "ready", "check_fail": False, "converge_after": 0}


def reset() -> None:
    STORE.clear()
    CALLS.clear()
    SWITCH.update(fail=None, state="ready", check_fail=False, converge_after=0)


class FakeAdapter:
    converges = False

    def __init__(self, config: dict[str, Any], secret: dict[str, Any]) -> None:
        self.kind = "fake"
        self.config = config
        self.secret = secret

    def check(self) -> CheckResult:
        CALLS.append(("check", ""))
        if SWITCH["check_fail"]:
            raise TargetError("deploy_target_call_failed", "x", detail="AccessDenied: no")
        return CheckResult(ok=True, detail="fake platform", identity="tester")

    def reconcile(self, wanted: Wanted, remote: dict[str, Any]) -> Seen:
        CALLS.append(("reconcile", wanted.name))
        if SWITCH["fail"]:
            code = SWITCH["fail"]
            SWITCH["fail"] = None
            raise TargetError(code, "boom", detail="Quota exceeded")
        STORE[wanted.name] = {
            "slots": {s.slot: {"percent": s.percent, "image": s.spec.image, "args": s.spec.args, "gpu": s.spec.gpu_count} for s in wanted.slots},
            "autoscale": dict(wanted.autoscale),
            "engine": wanted.engine,
        }
        return self.observe(wanted.name, {"slots": [s.slot for s in wanted.slots]})

    def observe(self, name: str, remote: dict[str, Any]) -> Seen:
        CALLS.append(("observe", name))
        obj = STORE.get(name)
        if obj is None:
            return Seen("missing", remote=remote)
        slots = {
            slot: SlotSeen(slot, SWITCH["state"], v["percent"], 1, 1) for slot, v in obj["slots"].items()
        }
        return Seen(SWITCH["state"], url=f"https://{name}.fake.example/predict", slots=slots, remote=dict(remote))

    def teardown(self, name: str, remote: dict[str, Any]) -> None:
        CALLS.append(("teardown", name))
        STORE.pop(name, None)
