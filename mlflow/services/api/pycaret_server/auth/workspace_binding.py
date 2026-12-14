"""Enforcement of workspace-bound API keys.

A key minted with a ``workspace_id`` acts as its owner *inside that workspace
only*. Every authorization decision in the API starts from a
:class:`~pycaret_server.db.WorkspaceMember` row (or the superuser flag), so
the binding is enforced there, once, instead of in each route:

* the request's database session is marked (:func:`bind_session`); from then
  on a ``SELECT`` that touches ``WorkspaceMember`` only sees rows of the bound
  workspace, so for this request the owner simply is not a member of any
  other one (404 / 403 exactly like a stranger, lists come back filtered);
* ``NotebookSession`` is filtered the same way: it is the one resource its
  owner may reach without a membership check;
* the superuser bypass is dropped (a bound key is never installation-wide);
* account-level routes, which are about the *user* and not about a workspace,
  are refused (:func:`is_account_route`).

Other tables are deliberately not filtered: their routes check membership,
and global uniqueness checks (endpoint slugs, workspace names) must keep
seeing every row.
"""

from __future__ import annotations

from sqlalchemy import event
from sqlalchemy.orm import ORMExecuteState, Session, with_loader_criteria

from pycaret_server.db import NotebookSession, WorkspaceMember

_INFO_KEY = "pycaret_bound_workspace_id"

#: Account routes a bound key may still call: who am I.
_ACCOUNT_ALLOWED = frozenset({("GET", "/api/v1/auth/me")})
_ACCOUNT_PREFIXES = ("/api/v1/auth/", "/api/v1/admin/", "/api/v1/setup/")
#: Creating a workspace would be an action outside the bound one.
_ACCOUNT_ROUTES = frozenset({("POST", "/api/v1/workspaces")})


def is_account_route(method: str, path: str) -> bool:
    """True when ``method path`` (a route template) concerns the user, not a workspace."""
    key = (method.upper(), path)
    if key in _ACCOUNT_ALLOWED:
        return False
    return key in _ACCOUNT_ROUTES or path.startswith(_ACCOUNT_PREFIXES)


def bind_session(db: Session, workspace_id: str) -> None:
    """Limit ``db`` to memberships of ``workspace_id`` for the rest of its life.

    Request sessions are created per request and discarded with it
    (``db.session.get_db``), so the mark cannot outlive the API key's request.
    """
    db.info[_INFO_KEY] = workspace_id


def bound_workspace_id(db: Session) -> str | None:
    """The workspace ``db`` is limited to, or ``None``."""
    return db.info.get(_INFO_KEY)


@event.listens_for(Session, "do_orm_execute")
def _filter_bound_session(state: ORMExecuteState) -> None:
    workspace_id = state.session.info.get(_INFO_KEY)
    if workspace_id is None or not state.is_select or state.is_column_load:
        return
    # Plain expressions (bound parameters), not lambdas: SQLAlchemy caches a
    # lambda's closure, and this value differs per request.
    state.statement = state.statement.options(
        with_loader_criteria(WorkspaceMember, WorkspaceMember.workspace_id == workspace_id),
        with_loader_criteria(NotebookSession, NotebookSession.workspace_id == workspace_id),
    )
