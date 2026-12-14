"""End-to-end lineage: data source -> dataset version -> recipe -> run / trial -> model version
-> deployment -> predictions, and the impact analysis built on it.

The graph is assembled on request from the relations the database already holds (so history
before this feature is covered) plus the stored ``Lineage`` edges recorded while things ran.
Edges point in the direction the data flows. Everything is scoped to one workspace and capped.
"""

from __future__ import annotations

from collections import defaultdict, deque
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server.db import (
    BatchPrediction,
    Dataset,
    DataSource,
    Deployment,
    Experiment,
    Lineage,
    Pipeline,
    PipelineSpec,
    PredictionRun,
    PredictionSchedule,
    Project,
    RegisteredModel,
    RegisteredModelVersion,
    Run,
    Trial,
)
from pycaret_server.entities import registry as _entity_registry

NODE_CAP = 5000
EDGE_CAP = 20000
_CORE_KINDS = (
    "data_source",
    "dataset_version",
    "pipeline_spec",
    "experiment",
    "run",
    "trial",
    "registered_model_version",
    "pipeline",
    "deployment",
    "prediction_run",
    "batch_prediction",
    "external_model_version",
)
# The core chain plus every other kind of the entity registry (feature views, notebooks, workflows,
# prompts, RAG indexes, dashboards, agents...): one list, so a new kind needs one line there.
KINDS = _CORE_KINDS + tuple(k for k in _entity_registry.kind_ids() if k not in _CORE_KINDS)
Node = tuple[str, str]


@dataclass
class Graph:
    nodes: dict[Node, dict[str, Any]] = field(default_factory=dict)
    edges: dict[tuple[Node, Node, str], dict[str, Any]] = field(default_factory=dict)
    truncated: bool = False

    def node(self, kind: str, ident: str, label: str | None = None, **attrs: Any) -> None:
        key = (kind, ident)
        cur = self.nodes.get(key)
        if cur is None:
            if len(self.nodes) >= NODE_CAP:
                self.truncated = True
                return
            self.nodes[key] = {"kind": kind, "id": ident, "label": label or f"{kind} {ident[:8]}", **attrs}
        elif label and cur.get("label", "").startswith(f"{kind} "):
            cur.update(label=label, **attrs)
        else:
            for k, v in attrs.items():
                cur.setdefault(k, v)

    def edge(self, s: Node, t: Node, relation: str, **meta: Any) -> None:
        if s == t:
            return
        if len(self.edges) >= EDGE_CAP:
            self.truncated = True
            return
        self.edges.setdefault((s, t, relation), meta)
        for kind, ident in (s, t):
            self.node(kind, ident)

    def adjacency(self) -> tuple[dict[Node, list[Node]], dict[Node, list[Node]]]:
        down: dict[Node, list[Node]] = defaultdict(list)
        up: dict[Node, list[Node]] = defaultdict(list)
        for s, t, _rel in self.edges:
            down[s].append(t)
            up[t].append(s)
        return down, up


def build(db: Session, workspace_id: str) -> Graph:
    g = Graph()
    for ds in db.scalars(select(DataSource).where(DataSource.workspace_id == workspace_id)).all():
        g.node("data_source", ds.id, ds.name, source_kind=ds.kind)
    versions = db.scalars(
        select(Dataset)
        .where(Dataset.workspace_id == workspace_id)
        .order_by(Dataset.created_at.desc())
        .limit(NODE_CAP)
    ).all()
    for v in versions:
        g.node("dataset_version", v.id, f"v{v.version}", version=v.version, status=v.status,
               rows=v.row_count, data_source_id=v.data_source_id)
        g.edge(("data_source", v.data_source_id), ("dataset_version", v.id), "has_version")
        if v.parent_id:
            g.edge(("dataset_version", v.parent_id), ("dataset_version", v.id), "parent_of")

    runs = db.execute(
        select(Run.id, Run.experiment_id, Run.status, Run.pipeline_spec_id, Run.pipeline_spec_version,
               Run.source, Experiment.name)
        .join(Experiment, Experiment.id == Run.experiment_id)
        .join(Project, Project.id == Experiment.project_id)
        .where(Project.workspace_id == workspace_id)
        .order_by(Run.created_at.desc())
        .limit(3000)
    ).all()
    spec_ids = {r.pipeline_spec_id for r in runs if r.pipeline_spec_id}
    specs = {}
    if spec_ids:
        specs = {s.id: s for s in db.scalars(select(PipelineSpec).where(PipelineSpec.id.in_(spec_ids))).all()}
    for r in runs:
        g.node("run", r.id, f"{r.name} run", status=r.status, source=r.source)
        g.node("experiment", r.experiment_id, r.name)
        g.edge(("experiment", r.experiment_id), ("run", r.id), "dispatched")
        if r.pipeline_spec_id and r.pipeline_spec_id in specs:
            sp = specs[r.pipeline_spec_id]
            g.node("pipeline_spec", sp.id, f"{sp.name} v{sp.version}", version=sp.version)
            g.edge(("pipeline_spec", sp.id), ("run", r.id), "recipe_of")

    rmvs = db.execute(
        select(RegisteredModelVersion, RegisteredModel.name)
        .join(RegisteredModel, RegisteredModel.id == RegisteredModelVersion.registered_model_id)
        .where(RegisteredModel.workspace_id == workspace_id)
        .order_by(RegisteredModelVersion.created_at.desc())
        .limit(2000)
    ).all()
    trial_ids = {v.trial_id for v, _n in rmvs if v.trial_id}
    trials = {}
    if trial_ids:
        trials = {t.id: t for t in db.scalars(select(Trial).where(Trial.id.in_(trial_ids))).all()}
    for v, name in rmvs:
        g.node("registered_model_version", v.id, f"{name} v{v.version}", version=v.version,
               model=name, stage=v.status)
        if v.trial_id and v.trial_id in trials:
            t = trials[v.trial_id]
            g.node("trial", t.id, t.name or t.model_id, model_id=t.model_id)
            if t.run_id:
                g.edge(("run", t.run_id), ("trial", t.id), "contains")
            g.edge(("trial", t.id), ("registered_model_version", v.id), "produced")
        if v.run_id:
            g.edge(("run", v.run_id), ("registered_model_version", v.id), "produced")

    deployments = db.scalars(select(Deployment).where(Deployment.workspace_id == workspace_id)).all()
    pipe_ids = {d.pipeline_id for d in deployments if d.pipeline_id}
    if pipe_ids:
        for p in db.scalars(select(Pipeline).where(Pipeline.id.in_(pipe_ids))).all():
            g.node("pipeline", p.id, f"{p.name} v{p.version}")
            if p.origin_run_id:
                g.edge(("run", p.origin_run_id), ("pipeline", p.id), "produced")
    for d in deployments:
        g.node("deployment", d.id, d.endpoint_slug, status=d.status)
        if d.registered_model_version_id:
            g.edge(("registered_model_version", d.registered_model_version_id), ("deployment", d.id), "deployed_from")
        elif d.pipeline_id:
            g.edge(("pipeline", d.pipeline_id), ("deployment", d.id), "deployed_from")
    dep_ids = [d.id for d in deployments]
    if dep_ids:
        for b in db.scalars(
            select(BatchPrediction).where(BatchPrediction.workspace_id == workspace_id)
            .order_by(BatchPrediction.created_at.desc()).limit(300)
        ).all():
            g.node("batch_prediction", b.id, b.input_filename or "batch", rows=b.n_rows)
            g.edge(("deployment", b.deployment_id), ("batch_prediction", b.id), "scored")
        for sch in db.scalars(select(PredictionSchedule).where(PredictionSchedule.workspace_id == workspace_id)).all():
            if sch.data_source_id:
                g.edge(("data_source", sch.data_source_id), ("deployment", sch.deployment_id), "scores_with")
        sched_dep = {s.id: s.deployment_id for s in db.scalars(
            select(PredictionSchedule).where(PredictionSchedule.workspace_id == workspace_id)).all()}
        for pr in db.scalars(
            select(PredictionRun).where(PredictionRun.workspace_id == workspace_id)
            .order_by(PredictionRun.created_at.desc()).limit(300)
        ).all():
            dep = sched_dep.get(pr.schedule_id)
            if dep:
                g.node("prediction_run", pr.id, "scheduled run", status=pr.status, rows=pr.rows_out)
                g.edge(("deployment", dep), ("prediction_run", pr.id), "scored")

    for e in db.scalars(
        select(Lineage).where(Lineage.workspace_id == workspace_id)
        .order_by(Lineage.created_at.desc()).limit(EDGE_CAP)
    ).all():
        g.edge((e.source_kind, e.source_id), (e.target_kind, e.target_id), e.relation, stored=True)
    _transfers(db, workspace_id, g)
    # Every other kind (features, notebooks, workflows, prompts, dashboards, agents...), then names and pages.
    from pycaret_server.entities import graph as entity_graph

    entity_graph.extend(db, workspace_id, g)
    entity_graph.finish(db, workspace_id, g)
    return g


def _transfers(db: Session, workspace_id: str, g: Graph) -> None:
    """Versions copied, exported or imported across workspaces and installations (govern2)."""
    from pycaret_server.govern2.models import ModelTransfer

    rows = db.scalars(
        select(ModelTransfer).where(ModelTransfer.workspace_id == workspace_id, ModelTransfer.local_version_id.is_not(None))
        .order_by(ModelTransfer.created_at.desc()).limit(500)
    ).all()
    for t in rows:
        peer_id = t.peer_version_id or t.bundle_sha256 or t.id
        where = "another workspace" if t.peer_kind == "workspace" else f"installation {t.peer_key_id or ''}".strip()
        g.node("external_model_version", peer_id, f"{t.peer_model_name or 'model'} v{t.peer_version or '?'} ({where})",
               peer_workspace_id=t.peer_workspace_id, peer_kind=t.peer_kind)
        local = ("registered_model_version", t.local_version_id)
        if t.direction == "import":
            g.edge(("external_model_version", peer_id), local, "imported_as")
        else:
            g.edge(local, ("external_model_version", peer_id), "exported_as")


def _serialise(g: Graph, keep: set[Node] | None = None) -> dict[str, Any]:
    nodes = [n for k, n in g.nodes.items() if keep is None or k in keep]
    edges = [
        {"source": {"kind": s[0], "id": s[1]}, "target": {"kind": t[0], "id": t[1]}, "relation": rel}
        for (s, t, rel) in g.edges
        if keep is None or (s in keep and t in keep)
    ]
    return {"nodes": nodes, "edges": edges, "truncated": g.truncated}


def _walk(adj: dict[Node, list[Node]], start: Node, depth: int) -> dict[Node, int]:
    seen = {start: 0}
    q: deque[Node] = deque([start])
    while q:
        cur = q.popleft()
        if seen[cur] >= depth:
            continue
        for nxt in adj.get(cur, ()):
            if nxt not in seen:
                seen[nxt] = seen[cur] + 1
                q.append(nxt)
    return seen


def subgraph(g: Graph, start: Node, direction: str = "both", depth: int = 4) -> dict[str, Any]:
    down, up = g.adjacency()
    keep: set[Node] = {start}
    if direction in ("down", "both"):
        keep |= set(_walk(down, start, depth))
    if direction in ("up", "both"):
        keep |= set(_walk(up, start, depth))
    return {"root": {"kind": start[0], "id": start[1]}, **_serialise(g, keep)}


def impact(g: Graph, start: Node, depth: int = 12) -> dict[str, Any]:
    """Everything downstream of ``start``: what changes if it changes."""
    down, _up = g.adjacency()
    reach = _walk(down, start, depth)
    reach.pop(start, None)
    by_kind: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for (kind, ident), hops in sorted(reach.items(), key=lambda kv: (kv[1], kv[0])):
        n = g.nodes.get((kind, ident), {"kind": kind, "id": ident, "label": ident[:8]})
        by_kind[kind].append({**n, "hops": hops})
    models = by_kind.get("registered_model_version", [])
    live = [d for d in by_kind.get("deployment", []) if d.get("status") not in ("archived", "stopped")]
    return {
        "root": {"kind": start[0], "id": start[1],
                 "label": g.nodes.get(start, {}).get("label")},
        "summary": {
            "runs": len(by_kind.get("run", [])),
            "model_versions": len(models),
            "models": len({m.get("model") for m in models if m.get("model")}),
            "deployments": len(by_kind.get("deployment", [])),
            "live_deployments": len(live),
            "predictions": len(by_kind.get("prediction_run", [])) + len(by_kind.get("batch_prediction", [])),
            "dashboards": len(by_kind.get("dashboard", [])),
            "reports": len(by_kind.get("report", [])) + len(by_kind.get("tracking_report", [])),
            "agents": len(by_kind.get("agent", [])),
            "queries": len(by_kind.get("query", [])),
            "notebooks": len(by_kind.get("notebook", [])),
            "workflows": len(by_kind.get("workflow", [])),
            "features": len(by_kind.get("feature_view", [])),
        },
        "affected": {k: by_kind.get(k, []) for k in KINDS if by_kind.get(k)},
        "truncated": g.truncated,
    }
