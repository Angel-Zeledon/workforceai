"""RBAC classification of the agent runtime routes (checked by ``test_agent_runtime.py``).

``viewer``  any workspace member (read-only roles included), annotators excluded.
``member``  a workspace member whose role may write; demo accounts are refused.
``approver``a member who is also a model approver (admins + designated approvers),
            never on a run they started unless nobody else could.
"""

from __future__ import annotations

W = "/api/v1/workspaces/{workspace_id}"

ROUTE_ROLES: dict[tuple[str, str], str] = {
    ("GET", f"{W}/agent-catalog"): "viewer",
    ("GET", f"{W}/agents"): "viewer",
    ("POST", f"{W}/agents"): "member",
    ("GET", f"{W}/agents/{{agent_id}}"): "viewer",
    ("PATCH", f"{W}/agents/{{agent_id}}"): "member",
    ("GET", f"{W}/agents/{{agent_id}}/versions"): "viewer",
    ("POST", f"{W}/agents/{{agent_id}}/versions"): "member",
    ("POST", f"{W}/agents/{{agent_id}}/runs"): "member",
    ("GET", f"{W}/agent-runs"): "viewer",
    ("GET", f"{W}/agent-runs/{{run_id}}"): "viewer",
    ("GET", f"{W}/agent-runs/{{run_id}}/steps"): "viewer",
    ("GET", f"{W}/agent-runs/{{run_id}}/trace"): "viewer",
    ("POST", f"{W}/agent-runs/{{run_id}}/cancel"): "member",
    ("GET", f"{W}/agent-approvals"): "viewer",
    ("POST", f"{W}/agent-approvals/{{approval_id}}/decision"): "approver",
    # Deployment tool manifest (``api/agent_tools.py``): members of the deployment's
    # workspace; a ``predict``-only API key may read it.
    ("GET", "/api/v1/deployments/{endpoint_slug}/tool-manifest"): "viewer",
}

# agents-ship routes (``api/agent_ship.py``; checked by ``test_agents_ship.py``).
# ``admin``  workspace admins (identity: it mints an API key).
# ``hook``   no session: the trigger's secret.  ``public``  no session: the embed token.
# ``caller`` a member (or ``agent``/``llm`` API key) calling a published agent.
SHIP_ROUTE_ROLES: dict[tuple[str, str], str] = {
    ("GET", f"{W}/agents/{{agent_id}}/triggers"): "viewer",
    ("POST", f"{W}/agents/{{agent_id}}/triggers"): "member",
    ("PATCH", f"{W}/agent-triggers/{{trigger_id}}"): "member",
    ("DELETE", f"{W}/agent-triggers/{{trigger_id}}"): "member",
    ("POST", f"{W}/agent-triggers/{{trigger_id}}/fire"): "member",
    ("POST", f"{W}/agent-triggers/{{trigger_id}}/rotate-secret"): "member",
    ("GET", f"{W}/agent-trigger-events"): "viewer",
    ("POST", "/api/v1/agent-hooks/{trigger_id}"): "hook",
    ("GET", f"{W}/agent-publications"): "viewer",
    ("POST", f"{W}/agents/{{agent_id}}/publications"): "member",
    ("PATCH", f"{W}/agent-publications/{{publication_id}}"): "member",
    ("DELETE", f"{W}/agent-publications/{{publication_id}}"): "member",
    ("GET", f"{W}/agent-publications/{{publication_id}}/gate"): "viewer",
    ("POST", f"{W}/agent-publications/{{publication_id}}/embed-token"): "member",
    ("POST", "/llm/v1/agents/{alias}/chat/completions"): "caller",
    ("GET", "/llm/v1/agents/{alias}/models"): "caller",
    ("GET", "/api/v1/public/agents/{token}"): "public",
    ("POST", "/api/v1/public/agents/{token}/chat"): "public",
    ("GET", f"{W}/agents/{{agent_id}}/threads"): "viewer",
    ("GET", f"{W}/agent-threads/{{thread_id}}/messages"): "viewer",
    ("DELETE", f"{W}/agent-threads/{{thread_id}}"): "member",
    ("GET", f"{W}/agents/{{agent_id}}/memories"): "viewer",
    ("POST", f"{W}/agents/{{agent_id}}/memories"): "member",
    ("DELETE", f"{W}/agent-memories/{{memory_id}}"): "member",
    ("GET", f"{W}/agents/{{agent_id}}/eval-sets"): "viewer",
    ("POST", f"{W}/agents/{{agent_id}}/eval-sets"): "member",
    ("PATCH", f"{W}/agent-eval-sets/{{set_id}}"): "member",
    ("DELETE", f"{W}/agent-eval-sets/{{set_id}}"): "member",
    ("POST", f"{W}/agent-eval-sets/{{set_id}}/runs"): "member",
    ("GET", f"{W}/agents/{{agent_id}}/eval-runs"): "viewer",
    ("GET", f"{W}/agent-eval-runs/{{eval_run_id}}"): "viewer",
    ("GET", f"{W}/agents/{{agent_id}}/identity"): "viewer",
    ("PUT", f"{W}/agents/{{agent_id}}/identity"): "admin",
    ("DELETE", f"{W}/agents/{{agent_id}}/identity"): "admin",
    ("GET", f"{W}/agent-costs"): "viewer",
    ("POST", f"{W}/agent-chat/{{alias}}"): "caller",
}
