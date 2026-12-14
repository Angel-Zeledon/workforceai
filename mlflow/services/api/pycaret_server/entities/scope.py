"""Which rows of a kind belong to a workspace (and a project), as SQL.

A row finds its workspace directly (``workspace_id``), through its project (an experiment) or
through a parent row (a run reaches its workspace by its experiment's project). The same plan
serves search, the lineage graph labels and the existence checks of ``link``.
"""

from __future__ import annotations

import string
from dataclasses import dataclass
from typing import Any

from sqlalchemy import Select, and_, literal, or_, select
from sqlalchemy.orm import Session

from pycaret_server.entities.registry import REGISTRY, EntityKind


@dataclass
class Plan:
    spec: EntityKind
    model: Any
    #: ``(table, on-clause)`` joins that lead from the model to the row that holds the workspace.
    joins: list[tuple[Any, Any]]
    workspace_col: Any
    project_col: Any | None
    value_attrs: list[str]

    def select(self) -> Select[Any]:
        """``select(id, <value columns>, project_id, parent_id)`` joined and ready for ``where``."""
        m = self.model
        cols: list[Any] = [m.id.label("_id")]
        cols += [getattr(m, a).label(a) for a in self.value_attrs]
        cols.append(self.project_col.label("_project_id") if self.project_col is not None else literal(None).label("_project_id"))
        parent = self.spec.column(self.spec.parent_attr)
        cols.append(parent.label("_parent_id") if parent is not None else literal(None).label("_parent_id"))
        stmt = select(*cols).select_from(m)
        for table, on in self.joins:
            stmt = stmt.join(table, on)
        return stmt

    def workspace_select(self) -> Select[Any]:
        """``select(workspace_id)`` of the rows of this kind (add ``where(model.id == ...)``)."""
        stmt = select(self.workspace_col).select_from(self.model)
        for table, on in self.joins:
            stmt = stmt.join(table, on)
        return stmt

    def in_workspace(
        self,
        workspace_id: str,
        visible_projects: set[str] | None,
        *,
        listing: bool = True,
        hidden_ids: set[str] | None = None,
    ) -> Any:
        """WHERE clause: the workspace, the caller's readable projects, no restricted rows the caller
        cannot see (``hidden_ids``), and (listing) no archived rows."""
        clauses = [self.workspace_col == workspace_id]
        if hidden_ids:
            clauses.append(self.model.id.notin_(sorted(hidden_ids)))
        if visible_projects is not None and self.project_col is not None:
            if visible_projects:
                clauses.append(or_(self.project_col.in_(sorted(visible_projects)), self.project_col.is_(None)))
            else:
                clauses.append(self.project_col.is_(None))
        if listing:
            archived = self.spec.column(self.spec.archived_attr)
            if archived is not None:
                clauses.append(archived.is_(None))
            flag = self.spec.column(self.spec.require_true)
            if flag is not None:
                clauses.append(flag.is_(True))
        return and_(*clauses)


def label_attrs(spec: EntityKind) -> list[str]:
    """Columns needed to label a row: the name and the fields of ``label_fmt``."""
    attrs: list[str] = []
    if spec.name_attr:
        attrs.append(spec.name_attr)
    if spec.label_fmt:
        attrs += [f for _, f, _, _ in string.Formatter().parse(spec.label_fmt) if f]
    out: list[str] = []
    for a in attrs:
        if a not in out and spec.column(a) is not None:
            out.append(a)
    return out


def plan_for(spec: EntityKind) -> Plan | None:
    """The scoping plan of ``spec`` or ``None`` when its model is unavailable or cannot be scoped."""
    model = spec.cls()
    if model is None:
        return None
    base = _scope(spec)
    if base is None:
        return None
    joins, ws_col, proj_col = base
    return Plan(spec, model, joins, ws_col, proj_col, label_attrs(spec))


def _scope(spec: EntityKind) -> tuple[list[tuple[Any, Any]], Any, Any | None] | None:
    model = spec.cls()
    if model is None:
        return None
    if spec.via:
        fk, parent_kind = spec.via
        parent = REGISTRY.get(parent_kind)
        fk_col = getattr(model, fk, None)
        pmodel = parent.cls() if parent else None
        if parent is None or pmodel is None or fk_col is None:
            return None
        sub = _scope(parent)
        if sub is None:
            return None
        pjoins, ws_col, proj_col = sub
        return [(pmodel, pmodel.id == fk_col), *pjoins], ws_col, proj_col
    proj_col = spec.column(spec.project_attr)
    if spec.workspace_attr:
        ws_col = spec.column(spec.workspace_attr)
        if ws_col is None:
            return None
        return [], ws_col, proj_col
    if proj_col is not None:
        project = REGISTRY["project"].cls()
        if project is None:
            return None
        return [(project, project.id == proj_col)], project.workspace_id, proj_col
    return None


def rows_by_id(
    db: Session,
    spec: EntityKind,
    workspace_id: str,
    ids: list[str],
    visible_projects: set[str] | None = None,
    hidden_ids: set[str] | None = None,
) -> dict[str, dict[str, Any]]:
    """``{id: {values..., "_project_id", "_parent_id"}}`` of the rows of ``ids`` that are in the workspace."""
    plan = plan_for(spec)
    if plan is None or not ids:
        return {}
    out: dict[str, dict[str, Any]] = {}
    for i in range(0, len(ids), 400):
        chunk = ids[i : i + 400]
        stmt = plan.select().where(
            plan.in_workspace(workspace_id, visible_projects, listing=False, hidden_ids=hidden_ids),
            plan.model.id.in_(chunk),
        )
        for row in db.execute(stmt).mappings():
            out[row["_id"]] = dict(row)
    return out
