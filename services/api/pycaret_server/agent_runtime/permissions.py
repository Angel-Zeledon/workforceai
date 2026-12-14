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
