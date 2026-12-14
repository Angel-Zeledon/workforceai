"""Lineage for every kind of entity: the edges the database already implies, names, pages, visibility.

``dataval.lineage.build`` assembles the core chain (source, dataset version, recipe, run, model
version, deployment, predictions). This module adds the other kinds from the foreign keys and
JSON references they already hold, then :func:`finish` gives every node its real name, its group
and the web page that opens it. Anything without a foreign key (a notebook reading a table, a
dashboard fed by a query) is an edge recorded with :func:`pycaret_server.entities.link`.

A builder that fails (a package missing from this build, a table not migrated yet) is skipped and
logged: lineage never takes the page down.
"""

from __future__ import annotations

import logging
from collections import defaultdict
from collections.abc import Callable
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server.entities import registry, scope

log = logging.getLogger(__name__)

PER_KIND_CAP = 1000
#: Literal ids a workflow definition names: param -> (kind, relation, "in" = flows into the workflow).
_WORKFLOW_REFS: dict[str, tuple[str, str, str]] = {
    "data_source_id": ("data_source", "input_of", "in"),
    "input_data_source_id": ("data_source", "input_of", "in"),
    "notebook_id": ("notebook", "step_of", "in"),
    "experiment_id": ("experiment", "runs", "out"),
    "deployment_id": ("deployment", "updates", "out"),
    "champion_deployment_id": ("deployment", "updates", "out"),
}


def _cls(kind: str) -> Any | None:
    spec = registry.get(kind)
    return spec.cls() if spec else None


def _model_and_versions(db: Session, ws: str, g: Any) -> None:
    from pycaret_server.db import RegisteredModel, RegisteredModelVersion

    rows = db.execute(
        select(RegisteredModelVersion.id, RegisteredModel.id, RegisteredModel.name)
        .join(RegisteredModel, RegisteredModel.id == RegisteredModelVersion.registered_model_id)
        .where(RegisteredModel.workspace_id == ws)
        .order_by(RegisteredModelVersion.created_at.desc())
        .limit(2000)
    ).all()
    for vid, mid, name in rows:
        if ("registered_model_version", vid) in g.nodes:
            g.node("registered_model", mid, name)
            g.edge(("registered_model", mid), ("registered_model_version", vid), "has_version")


def _experiments_and_recipes(db: Session, ws: str, g: Any) -> None:
    from pycaret_server.db import Experiment, PipelineSpec, Project

    for eid, name, pid, dsid in db.execute(
        select(Experiment.id, Experiment.name, Experiment.project_id, Experiment.data_source_id)
        .join(Project, Project.id == Experiment.project_id)
        .where(Project.workspace_id == ws, Experiment.data_source_id.is_not(None))
        .limit(PER_KIND_CAP)
    ).all():
        g.node("experiment", eid, name, project_id=pid)
        g.edge(("data_source", dsid), ("experiment", eid), "used_by")
    for sid, name, version, dataset_id in db.execute(
        select(PipelineSpec.id, PipelineSpec.name, PipelineSpec.version, PipelineSpec.dataset_id)
        .join(Experiment, Experiment.id == PipelineSpec.experiment_id)
        .join(Project, Project.id == Experiment.project_id)
        .where(Project.workspace_id == ws, PipelineSpec.dataset_id.is_not(None), PipelineSpec.deleted_at.is_(None))
        .limit(PER_KIND_CAP)
    ).all():
        g.node("pipeline_spec", sid, f"{name} v{version}")
        g.edge(("dataset_version", dataset_id), ("pipeline_spec", sid), "feeds")


def _features_and_metrics(db: Session, ws: str, g: Any) -> None:
    from pycaret_server.db import FeatureView, MetricDefinition

    for vid, name, version, dsid in db.execute(
        select(FeatureView.id, FeatureView.name, FeatureView.version, FeatureView.data_source_id)
        .where(FeatureView.workspace_id == ws, FeatureView.is_latest.is_(True), FeatureView.data_source_id.is_not(None))
        .limit(PER_KIND_CAP)
    ).all():
        g.node("feature_view", vid, f"{name} v{version}")
        g.edge(("data_source", dsid), ("feature_view", vid), "feeds")
    for mid, name, dsid in db.execute(
        select(MetricDefinition.id, MetricDefinition.name, MetricDefinition.data_source_id)
        .where(MetricDefinition.workspace_id == ws, MetricDefinition.archived_at.is_(None))
        .limit(PER_KIND_CAP)
    ).all():
        g.node("metric", mid, name)
        g.edge(("data_source", dsid), ("metric", mid), "defines")


def _packages_and_jobs(db: Session, ws: str, g: Any) -> None:
    from pycaret_server.db import HpoStudy, ModelPackage

    for pid, name, job_id, version_id in db.execute(
        select(ModelPackage.id, ModelPackage.name, ModelPackage.training_job_id, ModelPackage.registered_model_version_id)
        .where(ModelPackage.workspace_id == ws)
        .limit(PER_KIND_CAP)
    ).all():
        if job_id:
            g.node("model_package", pid, name)
            g.edge(("training_job", job_id), ("model_package", pid), "packaged_as")
        if version_id:
            g.node("model_package", pid, name)
            g.edge(("model_package", pid), ("registered_model_version", version_id), "registered_as")
    for sid, name, run_id in db.execute(
        select(HpoStudy.id, HpoStudy.name, HpoStudy.source_run_id)
        .where(HpoStudy.workspace_id == ws, HpoStudy.source_run_id.is_not(None))
        .limit(PER_KIND_CAP)
    ).all():
        g.node("hpo_study", sid, name)
        g.edge(("run", run_id), ("hpo_study", sid), "tuned_by")
    fj = _cls("finetune_job")
    if fj is not None:
        for jid, name, dsid, version_id in db.execute(
            select(fj.id, fj.name, fj.data_source_id, fj.registered_version_id)
            .where(fj.workspace_id == ws, fj.deleted_at.is_(None))
            .limit(PER_KIND_CAP)
        ).all():
            if dsid:
                g.node("finetune_job", jid, name)
                g.edge(("data_source", dsid), ("finetune_job", jid), "trained_on")
            if version_id:
                g.node("finetune_job", jid, name)
                g.edge(("finetune_job", jid), ("registered_model_version", version_id), "registered_as")


def _workflows(db: Session, ws: str, g: Any) -> None:
    pipe, run = _cls("workflow"), _cls("workflow_run")
    if pipe is None or run is None:
        return
    from pycaret_server.pipedag.models import PipedagVersion as ver

    for wid, name in db.execute(select(pipe.id, pipe.name).where(pipe.workspace_id == ws).limit(PER_KIND_CAP)).all():
        g.node("workflow", wid, name)
    for rid, wid, status in db.execute(
        select(run.id, run.pipeline_id, run.status).where(run.workspace_id == ws).order_by(run.created_at.desc()).limit(300)
    ).all():
        g.node("workflow_run", rid, f"run {rid[:8]}", status=status)
        g.edge(("workflow", wid), ("workflow_run", rid), "ran")
    latest = db.execute(
        select(ver.pipeline_id, ver.version, ver.spec).join(pipe, pipe.id == ver.pipeline_id)
        .where(pipe.workspace_id == ws, ver.version == pipe.latest_version).limit(300)
    ).all()
    for wid, _v, spec in latest:
        for step in (spec or {}).get("steps", []) if isinstance(spec, dict) else []:
            params = step.get("params") if isinstance(step, dict) else None
            if not isinstance(params, dict):
                continue
            for key, (kind, relation, flow) in _WORKFLOW_REFS.items():
                target = params.get(key)
                if isinstance(target, str) and 0 < len(target) <= 36 and "{" not in target:
                    a, b = (((kind, target), ("workflow", wid)) if flow == "in" else (("workflow", wid), (kind, target)))
                    g.edge(a, b, relation)


def _rag(db: Session, ws: str, g: Any) -> None:
    if _cls("rag_index") is None:
        return
    from pycaret_server.ragops.models import RagOpsRun

    for pid, cfg in db.execute(
        select(RagOpsRun.pipeline_id, RagOpsRun.config)
        .where(RagOpsRun.workspace_id == ws, RagOpsRun.pipeline_id.is_not(None))
        .order_by(RagOpsRun.created_at.desc()).limit(300)
    ).all():
        eval_set = (cfg or {}).get("eval_set_id") if isinstance(cfg, dict) else None
        if isinstance(eval_set, str) and eval_set:
            g.edge(("rag_eval_set", eval_set), ("rag_index", pid), "evaluates")


def _bi(db: Session, ws: str, g: Any) -> None:
    """Queries, dashboards and reports of the analyst packages, when this build has them."""
    query, dash, report = _cls("query"), _cls("dashboard"), _cls("report")
    if query is not None and hasattr(query, "data_source_id"):
        for qid, name, dsid in db.execute(
            select(query.id, query.name, query.data_source_id).where(query.workspace_id == ws, query.data_source_id.is_not(None)).limit(PER_KIND_CAP)
        ).all():
            g.node("query", qid, name)
            g.edge(("data_source", dsid), ("query", qid), "feeds")
    if dash is not None:
        from pycaret_server import db as dbpkg

        dv = getattr(dbpkg, "DashboardVersion", None)
        if dv is not None:
            rows = db.execute(
                select(dash.id, dash.name, dv.spec).join(dv, (dv.dashboard_id == dash.id) & (dv.version == dash.current_version))
                .where(dash.workspace_id == ws, dash.archived_at.is_(None)).limit(300)
            ).all()
            for did, name, spec in rows:
                g.node("dashboard", did, name)
                for panel in (spec or {}).get("panels", []) if isinstance(spec, dict) else []:
                    if not isinstance(panel, dict):
                        continue
                    for key, kind in (("saved_query_id", "query"), ("data_source_id", "data_source")):
                        src = panel.get(key)
                        if isinstance(src, str) and src:
                            g.edge((kind, src), ("dashboard", did), "feeds")
    if report is not None:
        for rid, name, dsid, source in db.execute(
            select(report.id, report.name, report.data_source_id, report.source).where(report.workspace_id == ws).limit(PER_KIND_CAP)
        ).all():
            g.node("report", rid, name)
            if dsid:
                g.edge(("data_source", dsid), ("report", rid), "feeds")
            if isinstance(source, dict):
                for key, kind in (("dashboard_id", "dashboard"), ("saved_query_id", "query"), ("query_id", "query")):
                    src = source.get(key)
                    if isinstance(src, str) and src:
                        g.edge((kind, src), ("report", rid), "feeds")


def _agents(db: Session, ws: str, g: Any) -> None:
    agent, ver = _cls("agent"), _cls("agent_version")
    if agent is None or ver is None:
        return
    from pycaret_server.db import Deployment

    slugs = dict(db.execute(select(Deployment.endpoint_slug, Deployment.id).where(Deployment.workspace_id == ws)).all())
    agent_ids = [r[0] for r in db.execute(select(agent.id).where(agent.workspace_id == ws).limit(300)).all()]
    newest: dict[str, tuple[str, Any]] = {}
    if agent_ids:
        for vid, aid, spec in db.execute(
            select(ver.id, ver.agent_id, ver.spec).where(ver.agent_id.in_(agent_ids)).order_by(ver.version.desc()).limit(3000)
        ).all():
            newest.setdefault(aid, (vid, spec))
    for aid, (vid, spec) in newest.items():
        g.node("agent", aid)
        g.edge(("agent", aid), ("agent_version", vid), "has_version")
        for tool in (spec or {}).get("tools", []) if isinstance(spec, dict) else []:
            if isinstance(tool, str) and tool.startswith("deployment:") and tool[11:] in slugs:
                g.edge(("deployment", slugs[tool[11:]]), ("agent", aid), "tool_of")


_BUILDERS: tuple[Callable[[Session, str, Any], None], ...] = (
    _model_and_versions,
    _experiments_and_recipes,
    _features_and_metrics,
    _packages_and_jobs,
    _workflows,
    _rag,
    _bi,
    _agents,
)


def extend(db: Session, workspace_id: str, g: Any) -> None:
    """Add the edges of every non-core kind to ``g``; a failing builder is skipped."""
    for builder in _BUILDERS:
        try:
            builder(db, workspace_id, g)
        except Exception:  # noqa: BLE001  lineage is best effort: one broken builder must not hide the rest
            log.warning("lineage builder %s failed", builder.__name__, exc_info=True)
            db.rollback()


def finish(db: Session, workspace_id: str, g: Any) -> None:
    """Names, groups and pages for every node (one query per kind, read from the registry)."""
    by_kind: dict[str, list[str]] = defaultdict(list)
    for kind, ident in g.nodes:
        by_kind[kind].append(ident)
    for kind, ids in by_kind.items():
        spec = registry.get(kind)
        plan_ok = spec is not None and scope.plan_for(spec) is not None
        try:
            rows = scope.rows_by_id(db, spec, workspace_id, ids) if spec is not None else {}
        except Exception:  # noqa: BLE001
            log.warning("lineage names for %s failed", kind, exc_info=True)
            db.rollback()
            rows = {}
        for ident in ids:
            node = g.nodes[(kind, ident)]
            row = rows.get(ident)
            if row is None:
                if spec is not None and plan_ok:
                    node["stale"] = True
                continue
            values = {k: v for k, v in row.items() if not k.startswith("_")}
            if node.get("label", "").startswith(f"{kind} "):
                node["label"] = spec.label_for(ident, values)  # type: ignore[union-attr]
            node["project_id"] = row.get("_project_id")
            node["parent_id"] = row.get("_parent_id")
    for (kind, ident), node in g.nodes.items():
        spec = registry.get(kind)
        node["group"] = spec.group if spec else "other"
        node["url"] = (
            None
            if spec is None or node.get("stale")
            else spec.url_for(workspace_id, ident, project_id=node.get("project_id"), parent_id=node.get("parent_id"))
        )


#: Child kinds that follow the access list of their parent kind.
_PARENT_KIND = {"dataset_version": "data_source", "agent_version": "agent", "workflow_run": "workflow"}


def apply_visibility(
    g: Any, visible_projects: set[str] | None, hidden: set[tuple[str, str]] | None = None
) -> None:
    """Hide the names of entities in projects the caller cannot read (``None`` = every project) and
    of restricted resources (``hidden``: ``(kind, id)`` pairs of items they may not see)."""
    if visible_projects is None and not hidden:
        return
    keep = {"kind", "id", "label", "url", "group", "stale"}
    for node in g.nodes.values():
        pid = node.get("project_id")
        parent_kind = _PARENT_KIND.get(node.get("kind", ""))
        masked = bool(hidden) and (
            (node.get("kind"), node.get("id")) in hidden
            or (parent_kind is not None and (parent_kind, node.get("parent_id")) in hidden)
        )
        if masked or (visible_projects is not None and pid and pid not in visible_projects):
            for k in [k for k in node if k not in keep]:
                del node[k]
            node.update(label=f"{node['kind']} {node['id'][:8]}", url=None, restricted=True)


def neighborhood(g: Any, start: tuple[str, str], depth: int = 6) -> dict[str, Any]:
    """Everything upstream and downstream of ``start``, grouped by kind, nearest first."""
    from pycaret_server.dataval import lineage

    down, up = g.adjacency()

    def collect(adj: dict[Any, list[Any]]) -> dict[str, list[dict[str, Any]]]:
        reach = lineage._walk(adj, start, depth)  # noqa: SLF001
        reach.pop(start, None)
        out: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for key, hops in sorted(reach.items(), key=lambda kv: (kv[1], kv[0])):
            node = g.nodes.get(key, {"kind": key[0], "id": key[1], "label": f"{key[0]} {key[1][:8]}"})
            out[key[0]].append(
                {k: node.get(k) for k in ("kind", "id", "label", "url", "group", "stale", "restricted") if k in node} | {"hops": hops}
            )
        return dict(out)

    return {
        "root": {"kind": start[0], "id": start[1], "label": g.nodes.get(start, {}).get("label")},
        "upstream": collect(up),
        "downstream": collect(down),
        "truncated": g.truncated,
    }
