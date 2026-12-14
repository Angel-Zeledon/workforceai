"""AI agents: build, run, publish, trigger, remember and evaluate (``client.agents``).

::

    a = client.agents.create(ws, "triage", {"instructions": "Summarise failed runs.",
                                            "tools": ["list_runs", "get_run"]})
    run = client.agents.run(ws, a["id"], "What failed today?", wait=True)
    print(run["output"]["answer"])
    pub = client.agents.publish(ws, a["id"], "triage", mcp=True)
    print(client.agents.ask(ws, "triage", "Anything new?")["content"])

The model proposes, the platform's policy decides, and every tool that changes something waits
for an approver unless the version allows it explicitly. Answers are advisory text.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from mlflow_es.resources import _poll

if TYPE_CHECKING:
    from mlflow_es._http import HTTPTransport

#: States after which an agent run only changes when a person decides.
AGENT_RUN_STOPS = ("succeeded", "failed", "cancelled", "waiting_approval")


class Agents:
    def __init__(self, http: HTTPTransport) -> None:
        self._http = http

    def _ws(self, workspace_id: str, path: str) -> str:
        return f"workspaces/{workspace_id}/{path}"

    # ------------------------------------------------------------ agents + versions

    def list(self, workspace_id: str) -> list[dict[str, Any]]:
        return self._http.json("GET", self._ws(workspace_id, "agents"))

    def get(self, workspace_id: str, agent_id: str) -> dict[str, Any]:
        return self._http.json("GET", self._ws(workspace_id, f"agents/{agent_id}"))

    def create(
        self, workspace_id: str, name: str, spec: dict[str, Any], *, description: str | None = None
    ) -> dict[str, Any]:
        body = {"name": name, "spec": spec, "description": description}
        return self._http.json("POST", self._ws(workspace_id, "agents"), json=body)

    def save_version(
        self, workspace_id: str, agent_id: str, spec: dict[str, Any], *, note: str | None = None
    ) -> dict[str, Any]:
        return self._http.json("POST", self._ws(workspace_id, f"agents/{agent_id}/versions"),
                               json={"spec": spec, "note": note})  # fmt: skip

    def set_budget(
        self, workspace_id: str, agent_id: str, monthly_usd: float | None
    ) -> dict[str, Any]:
        """Monthly spend cap (``None`` or 0 removes it)."""
        return self._http.json("PATCH", self._ws(workspace_id, f"agents/{agent_id}"),
                               json={"monthly_budget_usd": monthly_usd or 0})  # fmt: skip

    def catalog(self, workspace_id: str) -> dict[str, Any]:
        return self._http.json("GET", self._ws(workspace_id, "agent-catalog"))

    # ------------------------------------------------------------ runs

    def run(
        self, workspace_id: str, agent_id: str, input: Any = None, *, version: int | None = None,
        thread: str | None = None, wait: bool = False, timeout: float = 600.0,
        poll_interval: float = 1.0, sleep: Callable[[float], None] = time.sleep,
    ) -> dict[str, Any]:  # fmt: skip
        """Start a run; with ``wait`` return it once it ends or waits for an approval."""
        body: dict[str, Any] = {"input": input}
        if version is not None:
            body["version"] = version
        if thread:
            body["thread"] = thread
        run = self._http.json("POST", self._ws(workspace_id, f"agents/{agent_id}/runs"), json=body)
        if not wait:
            return run
        return _poll(lambda: self.get_run(workspace_id, run["id"]),
                     lambda r: r["status"] in AGENT_RUN_STOPS, timeout=timeout,
                     poll_interval=poll_interval, max_poll_interval=5.0, backoff=1.5, sleep=sleep,
                     what="agent run")  # fmt: skip

    def get_run(self, workspace_id: str, run_id: str) -> dict[str, Any]:
        return self._http.json("GET", self._ws(workspace_id, f"agent-runs/{run_id}"))

    def steps(self, workspace_id: str, run_id: str, *, after_seq: int = 0) -> list[dict[str, Any]]:
        return self._http.json("GET", self._ws(workspace_id, f"agent-runs/{run_id}/steps"),
                               params={"after_seq": after_seq})  # fmt: skip

    def approvals(self, workspace_id: str) -> list[dict[str, Any]]:
        return self._http.json("GET", self._ws(workspace_id, "agent-approvals"))

    def decide(
        self, workspace_id: str, approval_id: str, approve: bool, reason: str | None = None
    ) -> dict[str, Any]:
        return self._http.json("POST", self._ws(workspace_id, f"agent-approvals/{approval_id}/decision"),
                               json={"approve": approve, "reason": reason})  # fmt: skip

    # ------------------------------------------------------------ publishing

    def publish(
        self, workspace_id: str, agent_id: str, alias: str, **options: Any
    ) -> dict[str, Any]:
        """Options: version, chat_page, mcp, allowed_origins, gate_eval_set_id, gate_min_score."""
        return self._http.json("POST", self._ws(workspace_id, f"agents/{agent_id}/publications"),
                               json={"alias": alias, **options})  # fmt: skip

    def publications(self, workspace_id: str) -> list[dict[str, Any]]:
        return self._http.json("GET", self._ws(workspace_id, "agent-publications"))

    def move(self, workspace_id: str, publication_id: str, version: int) -> dict[str, Any]:
        """Point the alias at another version (the regression gate applies)."""
        return self._http.json("PATCH", self._ws(workspace_id, f"agent-publications/{publication_id}"),
                               json={"version": version})  # fmt: skip

    def ask(
        self, workspace_id: str, alias: str, message: str, *, thread: str | None = None
    ) -> dict[str, Any]:
        """One message to a published agent: ``{status, content, run_id, thread}``."""
        body: dict[str, Any] = {"message": message}
        if thread:
            body["thread"] = thread
        return self._http.json("POST", self._ws(workspace_id, f"agent-chat/{alias}"), json=body)

    # ------------------------------------------------------------ triggers

    def add_trigger(self, workspace_id: str, agent_id: str, kind: str, config: dict[str, Any] | None = None,
                    *, input: Any = None) -> dict[str, Any]:  # fmt: skip
        """``kind``: schedule ({"cron": ...}), webhook (secret in the answer once) or event ({"events": [...]})."""
        return self._http.json("POST", self._ws(workspace_id, f"agents/{agent_id}/triggers"),
                               json={"kind": kind, "config": config, "input": input})  # fmt: skip

    def triggers(self, workspace_id: str, agent_id: str) -> list[dict[str, Any]]:
        return self._http.json("GET", self._ws(workspace_id, f"agents/{agent_id}/triggers"))

    # ------------------------------------------------------------ memory

    def remember(self, workspace_id: str, agent_id: str, text: str) -> dict[str, Any]:
        return self._http.json(
            "POST", self._ws(workspace_id, f"agents/{agent_id}/memories"), json={"text": text}
        )

    def memories(
        self, workspace_id: str, agent_id: str, q: str | None = None
    ) -> list[dict[str, Any]]:
        return self._http.json(
            "GET", self._ws(workspace_id, f"agents/{agent_id}/memories"), params={"q": q}
        )

    # ------------------------------------------------------------ evaluation

    def create_eval_set(self, workspace_id: str, agent_id: str, name: str, cases: list[dict[str, Any]],
                        *, pass_threshold: float = 0.8, judge_endpoint: str | None = None) -> dict[str, Any]:  # fmt: skip
        return self._http.json("POST", self._ws(workspace_id, f"agents/{agent_id}/eval-sets"),
                               json={"name": name, "cases": cases, "pass_threshold": pass_threshold,
                                     "judge_endpoint": judge_endpoint})  # fmt: skip

    def evaluate(self, workspace_id: str, set_id: str, *, version: int | None = None, wait: bool = False,
                 timeout: float = 1800.0, sleep: Callable[[float], None] = time.sleep) -> dict[str, Any]:  # fmt: skip
        ev = self._http.json("POST", self._ws(workspace_id, f"agent-eval-sets/{set_id}/runs"),
                             json={"version": version})  # fmt: skip
        if not wait:
            return ev
        return _poll(lambda: self._http.json("GET", self._ws(workspace_id, f"agent-eval-runs/{ev['id']}")),
                     lambda e: e["status"] in ("passed", "failed", "error"), timeout=timeout,
                     poll_interval=2.0, max_poll_interval=10.0, backoff=1.5, sleep=sleep,
                     what="agent evaluation")  # fmt: skip

    def costs(self, workspace_id: str, *, days: int = 30) -> dict[str, Any]:
        return self._http.json("GET", self._ws(workspace_id, "agent-costs"), params={"days": days})
