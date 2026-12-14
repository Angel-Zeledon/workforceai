"""The tool registry: what an agent may ask for, with JSON schemas and a risk class.

Every built-in calls the platform's REST routes as the run's initiator (``platform.py``), so a
tool can never do more than that person could by hand. Risk classes:

* ``read``        changes nothing; runs on its own.
* ``write``       changes something that can be undone or ignored (a comment); waits for a
                  human unless the spec says ``auto``.
* ``destructive`` repoints or removes something people rely on; always waits for a human
                  (or is refused), never ``auto``.

``deployment:<slug>`` is a tool per deployed model, described by the deployment's tool
manifest (``GET /deployments/{slug}/tool-manifest``).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from pycaret_server.agent_runtime.errors import AgentError
from pycaret_server.agent_runtime.platform import PlatformClient

RISKS = ("read", "write", "destructive")
MAX_PREDICT_ROWS = 100


@dataclass
class ToolContext:
    client: PlatformClient
    workspace_id: str
    idem_key: str
    #: agents-ship: the run calling the tool (memory and child-agent tools need it).
    run_id: str | None = None
    spec: dict[str, Any] | None = None


@dataclass
class Tool:
    name: str
    description: str
    input_schema: dict[str, Any]
    risk: str
    handler: Callable[[ToolContext, dict[str, Any]], Any]
    output_schema: dict[str, Any] = field(default_factory=lambda: {"type": "object"})
    #: Safe to run again after a crash with the same idempotency key.
    replay_safe: bool = False

    def describe(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "risk": self.risk,
            "input_schema": self.input_schema,
            "output_schema": self.output_schema,
            "replay_safe": self.replay_safe,
        }


def _ok(r: Any, tool: str) -> Any:
    if 200 <= r.status < 300:
        return r.body
    code = r.body.get("code") if isinstance(r.body, dict) else None
    detail = r.body.get("detail") if isinstance(r.body, dict) else None
    raise AgentError(
        "agent_tool_failed",
        f"The tool {tool} failed.",
        tool=tool,
        status=r.status,
        upstream_code=code,
        detail=str(detail)[:300] if detail else None,
    )


# ------------------------------------------------------------------ built-ins


def _list_deployments(ctx: ToolContext, args: dict[str, Any]) -> Any:
    r = ctx.client.request(
        "GET", "/agent-tools", params={"workspace_id": ctx.workspace_id, "limit": 50}
    )
    return {"deployments": _ok(r, "list_deployments")}


def _describe_deployment(ctx: ToolContext, args: dict[str, Any]) -> Any:
    r = ctx.client.request("GET", f"/deployments/{args['slug']}/tool-manifest")
    return _ok(r, "describe_deployment")


def _predict(slug: str, rows: list[Any], ctx: ToolContext, tool: str) -> Any:
    r = ctx.client.request(
        "POST", f"/deployments/{slug}/predict", json={"rows": rows}, idem_key=ctx.idem_key
    )
    return _ok(r, tool)


def _predict_tool(ctx: ToolContext, args: dict[str, Any]) -> Any:
    return _predict(args["slug"], args["rows"], ctx, "predict")


def _list_runs(ctx: ToolContext, args: dict[str, Any]) -> Any:
    params: dict[str, Any] = {"limit": int(args.get("limit") or 20)}
    if args.get("status"):
        params["status"] = args["status"]
    r = ctx.client.request("GET", f"/workspaces/{ctx.workspace_id}/runs", params=params)
    body = _ok(r, "list_runs")
    items = body.get("items", []) if isinstance(body, dict) else []
    keep = (
        "id",
        "status",
        "experiment_id",
        "project_id",
        "best_model_id",
        "best_score",
        "created_at",
    )
    return {"total": body.get("total") if isinstance(body, dict) else None,
            "runs": [{k: it.get(k) for k in keep if k in it} for it in items]}  # fmt: skip


def _get_run(ctx: ToolContext, args: dict[str, Any]) -> Any:
    return _ok(ctx.client.request("GET", f"/runs/{args['run_id']}"), "get_run")


def _comment_on_run(ctx: ToolContext, args: dict[str, Any]) -> Any:
    r = ctx.client.request(
        "POST",
        f"/runs/{args['run_id']}/comments",
        json={"body": args["body"]},
        idem_key=ctx.idem_key,
    )
    body = _ok(r, "comment_on_run")
    return {"comment_id": body.get("id") if isinstance(body, dict) else None}


def _rollback_deployment(ctx: ToolContext, args: dict[str, Any]) -> Any:
    r = ctx.client.request(
        "POST",
        f"/deployments/{args['deployment_id']}/rollback",
        json={"pipeline_id": args["pipeline_id"]},
        idem_key=ctx.idem_key,
    )
    return _ok(r, "rollback_deployment")


# ------------------------------------------------------------------ agents-ship tools


def _remember(ctx: ToolContext, args: dict[str, Any]) -> Any:
    from pycaret_server.agent_runtime import memory
    from pycaret_server.agent_runtime.models import AgentRtAgent, AgentRtRun
    from pycaret_server.db import get_session

    db = get_session()
    try:
        run = db.get(AgentRtRun, ctx.run_id) if ctx.run_id else None
        agent = db.get(AgentRtAgent, run.agent_id) if run is not None else None
        if agent is None:
            raise AgentError("agent_tool_failed", "The tool remember failed.", tool="remember")
        mem = (ctx.spec or {}).get("memory") or {}
        if not mem.get("long_term"):
            raise AgentError("agent_memory_off", "Long-term memory is off for this agent.")
        try:
            row = memory.remember(db, agent, args["text"], retention_days=mem.get("retention_days"),
                                  run_id=run.id, user_id=run.initiated_by)  # fmt: skip
        except Exception as exc:  # noqa: BLE001 - a plan cap surfaces as a coded tool error
            code = getattr(exc, "code", None) or "agent_tool_failed"
            db.rollback()
            raise AgentError(code, "The memory item was not stored.", tool="remember") from exc
        db.commit()
        return {"memory_id": row.id, "expires_at": row.expires_at.isoformat() if row.expires_at else None}
    finally:
        db.close()


def _recall(ctx: ToolContext, args: dict[str, Any]) -> Any:
    from pycaret_server.agent_runtime import memory
    from pycaret_server.agent_runtime.models import AgentRtRun
    from pycaret_server.db import get_session

    db = get_session()
    try:
        run = db.get(AgentRtRun, ctx.run_id) if ctx.run_id else None
        if run is None:
            return {"items": []}
        k = int(args.get("k") or 5)
        return {"items": memory.recall(db, run.agent_id, args["query"], k)}
    finally:
        db.close()


def _rag_query(pipeline_id: str, query: str, top_k: int, ctx: ToolContext, tool: str) -> Any:
    r = ctx.client.request("POST", f"/ragops/pipelines/{pipeline_id}/query",
                           json={"query": query[:2000], "top_k": top_k})  # fmt: skip
    body = _ok(r, tool)
    keep = ("document", "page", "text", "score")
    return {"passages": [{k: p.get(k) for k in keep} for p in (body.get("passages") or [])]}


def rag_tool(pipeline_id: str) -> Tool:
    name = f"rag:{pipeline_id}"

    def handler(ctx: ToolContext, args: dict[str, Any]) -> Any:
        return _rag_query(pipeline_id, args["query"], int(args.get("top_k") or 4), ctx, name)

    return Tool(name, f"Passages of the RAG pipeline {pipeline_id} most relevant to a query.",
                {"type": "object", "properties": {
                    "query": {"type": "string", "minLength": 1, "maxLength": 2000},
                    "top_k": {"type": "integer", "minimum": 1, "maximum": 10}},
                 "required": ["query"], "additionalProperties": False},
                "read", handler, replay_safe=True)  # fmt: skip


def ask_data_tool(data_source_id: str) -> Tool:
    name = f"ask_data:{data_source_id}"

    def handler(ctx: ToolContext, args: dict[str, Any]) -> Any:
        r = ctx.client.request("POST", f"/llm/data-sources/{data_source_id}/ask",
                               json={"question": args["question"]})  # fmt: skip
        body = _ok(r, name)
        if not isinstance(body, dict):
            return {"answer": body}
        keep = ("summary", "answer", "result", "metric_info", "plan")
        return {k: body.get(k) for k in keep if k in body}

    return Tool(name, ("A governed question about the data source " + data_source_id +
                       " (its metrics and row security apply); the platform plans and runs it."),
                {"type": "object", "properties": {
                    "question": {"type": "string", "minLength": 1, "maxLength": 1000}},
                 "required": ["question"], "additionalProperties": False},
                "read", handler, replay_safe=True)  # fmt: skip


def saved_query_tool(query_id: str) -> Tool:
    name = f"saved_query:{query_id}"

    def handler(ctx: ToolContext, args: dict[str, Any]) -> Any:
        r = ctx.client.request(
            "POST", f"/workspaces/{ctx.workspace_id}/queries/saved/{query_id}/run",
            json={"params": args.get("params") or {}, "limit": int(args.get("limit") or 100)},
        )
        if r.status == 404 and not _has_saved_queries():
            raise AgentError("agent_tool_unavailable", f"The tool {name} is not available right now.",
                             tool=name)  # fmt: skip
        return _ok(r, name)

    return Tool(name, f"Run the saved query {query_id} (its row security applies) with parameters.",
                {"type": "object", "properties": {
                    "params": {"type": "object"},
                    "limit": {"type": "integer", "minimum": 1, "maximum": 500}},
                 "additionalProperties": False},
                "read", handler, replay_safe=True)  # fmt: skip


def _has_saved_queries() -> bool:
    """Seam: analyst saved queries (``pycaret_server.queries``) are installed."""
    import importlib.util

    return importlib.util.find_spec("pycaret_server.queries") is not None


def agent_tool(agent_name: str) -> Tool:
    name = f"agent:{agent_name}"

    def handler(ctx: ToolContext, args: dict[str, Any]) -> Any:
        from pycaret_server.agent_runtime.dispatch import run_child

        return run_child(ctx.run_id or "", agent_name, args.get("input"), idem_key=ctx.idem_key)

    return Tool(name, (f"Ask the agent '{agent_name}' to do a task; returns its final answer "
                       "(its own tools, limits and approvals apply)."),
                {"type": "object", "properties": {"input": {}}, "required": ["input"],
                 "additionalProperties": False},
                "write", handler)  # fmt: skip


_SLUG = {"type": "string", "minLength": 1, "maxLength": 100, "pattern": "^[A-Za-z0-9_-]+$"}
_ID = {"type": "string", "minLength": 1, "maxLength": 64}
_ROWS = {"type": "array", "minItems": 1, "maxItems": MAX_PREDICT_ROWS, "items": {"type": "object"}}

BUILTINS: dict[str, Tool] = {
    t.name: t
    for t in (
        Tool(
            "list_deployments",
            "Deployed models of this workspace that can be called, with their endpoint name.",
            {"type": "object", "properties": {}, "additionalProperties": False},
            "read",
            _list_deployments,
            replay_safe=True,
        ),
        Tool(
            "describe_deployment",
            "The tool manifest of one deployed model: what it predicts and its input columns.",
            {
                "type": "object",
                "properties": {"slug": _SLUG},
                "required": ["slug"],
                "additionalProperties": False,
            },  # fmt: skip
            "read",
            _describe_deployment,
            replay_safe=True,
        ),
        Tool(
            "predict",
            f"Predictions of a deployed model for up to {MAX_PREDICT_ROWS} rows.",
            {
                "type": "object",
                "properties": {"slug": _SLUG, "rows": _ROWS},
                "required": ["slug", "rows"],
                "additionalProperties": False,
            },  # fmt: skip
            "read",
            _predict_tool,
            replay_safe=True,
        ),
        Tool(
            "list_runs",
            "Recent training runs of the workspace (newest first), optionally by status.",
            {
                "type": "object",
                "properties": {
                    "status": {
                        "type": "string",
                        "enum": ["queued", "running", "succeeded", "failed", "cancelled"],
                    },
                    "limit": {"type": "integer", "minimum": 1, "maximum": 50},
                },
                "additionalProperties": False,
            },
            "read",
            _list_runs,
            replay_safe=True,
        ),
        Tool(
            "get_run",
            "One training run: status, task, target, metrics and best model.",
            {
                "type": "object",
                "properties": {"run_id": _ID},
                "required": ["run_id"],
                "additionalProperties": False,
            },  # fmt: skip
            "read",
            _get_run,
            replay_safe=True,
        ),
        Tool(
            "comment_on_run",
            "Post a comment on a training run (visible to everyone who can read the run).",
            {
                "type": "object",
                "properties": {
                    "run_id": _ID,
                    "body": {"type": "string", "minLength": 1, "maxLength": 4000},
                },
                "required": ["run_id", "body"],
                "additionalProperties": False,
            },
            "write",
            _comment_on_run,
        ),
        Tool(
            "remember",
            "Store a short fact in the agent's long-term memory (kept for the retention period).",
            {"type": "object", "properties": {
                "text": {"type": "string", "minLength": 1, "maxLength": 4000}},
             "required": ["text"], "additionalProperties": False},  # fmt: skip
            "write",
            _remember,
        ),
        Tool(
            "recall",
            "Search the agent's long-term memory for items relevant to a query.",
            {"type": "object", "properties": {
                "query": {"type": "string", "minLength": 1, "maxLength": 1000},
                "k": {"type": "integer", "minimum": 1, "maximum": 10}},
             "required": ["query"], "additionalProperties": False},  # fmt: skip
            "read",
            _recall,
            replay_safe=True,
        ),
        Tool(
            "rollback_deployment",
            "Point a deployment back at another model version of the same family.",
            {
                "type": "object",
                "properties": {"deployment_id": _ID, "pipeline_id": _ID},
                "required": ["deployment_id", "pipeline_id"],
                "additionalProperties": False,
            },
            "destructive",
            _rollback_deployment,
        ),
    )
}


def catalogue() -> list[dict[str, Any]]:
    return [t.describe() for t in BUILTINS.values()]


def risks() -> dict[str, str]:
    return {name: t.risk for name, t in BUILTINS.items()}


def deployment_tool(slug: str, manifest: dict[str, Any] | None) -> Tool:
    """The tool of one deployed model, its input schema taken from the deployment's manifest."""
    name = f"deployment:{slug}"
    schema = (manifest or {}).get("input_schema") or {
        "type": "object",
        "properties": {"rows": _ROWS},
        "required": ["rows"],
    }
    desc = (manifest or {}).get("description") or f"Predictions of the deployed model {slug}."

    def handler(ctx: ToolContext, args: dict[str, Any]) -> Any:
        return _predict(slug, args["rows"], ctx, name)

    return Tool(name, desc, schema, "read", handler, replay_safe=True)


def resolve(name: str, client: PlatformClient | None = None) -> Tool:
    """The tool behind ``name`` (a deployment tool reads its manifest through ``client``)."""
    if name in BUILTINS:
        return BUILTINS[name]
    if name.startswith("deployment:"):
        slug = name.split(":", 1)[1]
        manifest = None
        if client is not None:
            r = client.request("GET", f"/deployments/{slug}/tool-manifest")
            if r.status == 200 and isinstance(r.body, dict):
                manifest = r.body
            else:
                raise AgentError(
                    "agent_tool_unavailable",
                    f"The tool {name} is not available right now.",
                    tool=name,
                )
        return deployment_tool(slug, manifest)
    for prefix, make in (("rag:", rag_tool), ("ask_data:", ask_data_tool),
                         ("saved_query:", saved_query_tool), ("agent:", agent_tool)):  # fmt: skip
        if name.startswith(prefix):
            return make(name[len(prefix):])
    raise AgentError("agent_tool_unknown", f"There is no tool named {name}.", tool=name)
