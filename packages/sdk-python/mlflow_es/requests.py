"""Requests to the data-science team: ``client.requests``.

An analyst (or anyone) asks a question with its context; the team accepts, works, and delivers by
linking the run, model, deployment or dashboard that answers it::

    r = client.requests.create(ws_id, "Why do renewals drop in Q4?", "Which accounts are at risk?",
                               target_metric="renewal_rate", context_kind="query", context_id=query_id)
    client.requests.comment(ws_id, r["id"], "Can you split by region?")
    client.requests.accept(ws_id, r["id"])                      # opens a draft project and the dataset
    client.requests.deliver(ws_id, r["id"], links=[{"kind": "registered_model", "id": model_id}])

Statuses: ``open``, ``accepted``, ``in_progress``, ``delivered``, ``declined``, ``cancelled``.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from mlflow_es._http import HTTPTransport

#: Statuses in which a request is still being worked on.
OPEN_STATUSES = ("open", "accepted", "in_progress")


class Requests:
    """Data-science requests of a workspace."""

    def __init__(self, http: HTTPTransport) -> None:
        self._http = http

    def _path(self, workspace_id: str, request_id: str | None = None, *tail: str) -> str:
        base = f"workspaces/{workspace_id}/requests"
        return "/".join([base, request_id, *tail]) if request_id else base

    # ---------------------------------------------------------------- read

    def list(
        self,
        workspace_id: str,
        *,
        status: str | Sequence[str] | None = None,
        mine: str = "any",
        priority: str | None = None,
        q: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict[str, Any]:
        """``{"items", "total", "counts", "usage"}``; ``mine`` is ``any``, ``asked`` or ``assigned``."""
        params: dict[str, Any] = {"mine": mine, "limit": limit, "offset": offset}
        if status:
            params["status"] = status if isinstance(status, str) else ",".join(status)
        if priority:
            params["priority"] = priority
        if q:
            params["q"] = q
        return self._http.json("GET", self._path(workspace_id), params=params)

    def get(self, workspace_id: str, request_id: str) -> dict[str, Any]:
        """One request with its conversation (comments, status changes, links)."""
        return self._http.json("GET", self._path(workspace_id, request_id))

    def triage_users(self, workspace_id: str) -> list[dict[str, Any]]:
        """Members who can take a request."""
        return list(self._http.json("GET", self._path(workspace_id, "triage-users")))

    # --------------------------------------------------------------- write

    def create(
        self,
        workspace_id: str,
        title: str,
        question: str,
        *,
        target_metric: str | None = None,
        priority: str = "normal",
        due_date: str | None = None,
        assignee_id: str | None = None,
        context_kind: str = "none",
        context_id: str | None = None,
        context_name: str | None = None,
        context: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Ask the team. ``context_kind``: question, query, pivot, dashboard, dataset or none."""
        body = {
            "title": title,
            "question": question,
            "target_metric": target_metric,
            "priority": priority,
            "due_date": due_date,
            "assignee_id": assignee_id,
            "context_kind": context_kind,
            "context_id": context_id,
            "context_name": context_name,
            "context": dict(context) if context else None,
        }
        return self._http.json("POST", self._path(workspace_id), json=body)

    def update(self, workspace_id: str, request_id: str, **fields: Any) -> dict[str, Any]:
        """Change ``title``, ``question``, ``target_metric``, ``priority``, ``due_date``."""
        return self._http.json("PATCH", self._path(workspace_id, request_id), json=fields)

    def comment(self, workspace_id: str, request_id: str, body: str) -> dict[str, Any]:
        """Add a comment; ``@name`` notifies that member."""
        return self._http.json(
            "POST", self._path(workspace_id, request_id, "comments"), json={"body": body}
        )

    def cancel(self, workspace_id: str, request_id: str) -> dict[str, Any]:
        return self._http.json("POST", self._path(workspace_id, request_id, "cancel"))

    def reopen(self, workspace_id: str, request_id: str) -> dict[str, Any]:
        return self._http.json("POST", self._path(workspace_id, request_id, "reopen"))

    # -------------------------------------------------------------- triage

    def accept(
        self,
        workspace_id: str,
        request_id: str,
        *,
        assignee_id: str | None = None,
        create_project: bool = True,
        materialize: bool = True,
        project_name: str | None = None,
        brief: str | None = None,
    ) -> dict[str, Any]:
        """Take the request: a draft project, the question's data as a dataset, and a brief."""
        body = {
            "assignee_id": assignee_id,
            "create_project": create_project,
            "materialize": materialize,
            "project_name": project_name,
            "brief": brief,
        }
        return self._http.json("POST", self._path(workspace_id, request_id, "accept"), json=body)

    def start(self, workspace_id: str, request_id: str) -> dict[str, Any]:
        return self._http.json("POST", self._path(workspace_id, request_id, "start"))

    def decline(self, workspace_id: str, request_id: str, reason: str) -> dict[str, Any]:
        return self._http.json(
            "POST", self._path(workspace_id, request_id, "decline"), json={"reason": reason}
        )

    def assign(self, workspace_id: str, request_id: str, assignee_id: str | None) -> dict[str, Any]:
        return self._http.json(
            "POST",
            self._path(workspace_id, request_id, "assign"),
            json={"assignee_id": assignee_id},
        )

    def link(
        self, workspace_id: str, request_id: str, links: Sequence[Mapping[str, str]]
    ) -> dict[str, Any]:
        """Attach what answers it: ``{"kind": "run|experiment|registered_model|deployment|dashboard|...", "id": ...}``."""
        return self._http.json(
            "POST",
            self._path(workspace_id, request_id, "links"),
            json={"links": [dict(i) for i in links]},
        )

    def unlink(self, workspace_id: str, request_id: str, kind: str, item_id: str) -> dict[str, Any]:
        return self._http.json(
            "DELETE", self._path(workspace_id, request_id, "links", kind, item_id)
        )

    def deliver(
        self,
        workspace_id: str,
        request_id: str,
        *,
        links: Sequence[Mapping[str, str]] = (),
        note: str | None = None,
    ) -> dict[str, Any]:
        """Close the loop: link the answer (or add a note) and mark it delivered."""
        body = {"links": [dict(i) for i in links], "note": note}
        return self._http.json("POST", self._path(workspace_id, request_id, "deliver"), json=body)

    def save_brief(
        self, workspace_id: str, request_id: str, brief: str, *, by: str = "human"
    ) -> dict[str, Any]:
        return self._http.json(
            "PUT", self._path(workspace_id, request_id, "brief"), json={"brief": brief, "by": by}
        )

    def draft_brief(self, workspace_id: str, request_id: str) -> dict[str, Any]:
        """An advisory draft of the brief (from your LLM, or a template). Nothing is saved."""
        return self._http.json(
            "POST", f"llm/workspaces/{workspace_id}/requests/{request_id}/brief-draft"
        )
