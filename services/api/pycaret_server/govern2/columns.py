"""Column-level lineage: which source columns reach a model, through which steps.

Derived on request from what the database already holds, so history is covered:

* the dataset version a recipe (pipeline spec) was built on, with its columns;
* the recipe's enabled steps in order (each step names the columns it touches);
* the target of the experiment.

A step that touches columns rewrites them (one edge per column, labelled with the step type);
a ``drop*`` step ends them; steps that combine columns (PCA, interactions, polynomial features)
make one new column fed by all they read. What is left, minus the target, are the model inputs;
they feed the model's ``prediction`` and the target feeds its ``label``. Nothing is guessed about
columns a step creates by itself (one-hot encoders create names the recipe does not list), those
are reported in ``notes`` instead.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from pycaret_server.db import (
    Dataset,
    DataSource,
    Deployment,
    Experiment,
    PipelineSpec,
    Project,
    RegisteredModel,
    RegisteredModelVersion,
    Run,
)

#: Step types that read several columns and write one new column.
COMBINERS = frozenset({"pca", "polynomial_features", "interaction_features", "feature_interactions", "kernel_pca", "ica"})
NODE_CAP = 4000


def _is_drop(step_type: str) -> bool:
    return step_type.startswith("drop") or step_type.startswith("remove")


def _columns_of(ds: Dataset | None) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for c in ((ds.schema_json or {}).get("columns") or []) if ds is not None else []:
        if isinstance(c, dict) and c.get("name") is not None:
            out.append({"name": str(c["name"]), "dtype": c.get("dtype") or c.get("type")})
        elif isinstance(c, str):
            out.append({"name": c, "dtype": None})
    return out


def dataset_for(db: Session, experiment: Experiment | None, spec: PipelineSpec | None, run: Run | None) -> Dataset | None:
    """The dataset version a recipe or run read: the spec's, else the source's latest at run time."""
    if spec is not None and spec.dataset_id:
        ds = db.get(Dataset, spec.dataset_id)
        if ds is not None:
            return ds
    sid = experiment.data_source_id if experiment is not None else None
    if not sid:
        return None
    q = select(Dataset).where(Dataset.data_source_id == sid).order_by(Dataset.created_at.desc())
    if run is not None and run.created_at is not None:
        before = db.scalars(q.where(Dataset.created_at <= run.created_at).limit(1)).first()
        if before is not None:
            return before
    return db.scalars(q.limit(1)).first()


class _Graph:
    def __init__(self) -> None:
        self.nodes: dict[str, dict[str, Any]] = {}
        self.edges: list[dict[str, Any]] = []
        self.truncated = False

    def node(self, ident: str, name: str, stage: str, **attrs: Any) -> str:
        if ident not in self.nodes:
            if len(self.nodes) >= NODE_CAP:
                self.truncated = True
                return ident
            self.nodes[ident] = {"id": ident, "name": name, "stage": stage, **attrs}
        return ident

    def edge(self, source: str, target: str, relation: str) -> None:
        if source in self.nodes and target in self.nodes:
            self.edges.append({"source": source, "target": target, "relation": relation})


def build(
    db: Session,
    *,
    dataset: Dataset | None,
    steps: list[dict[str, Any]],
    target: str | None,
    label: str,
) -> dict[str, Any]:
    """The column graph of one recipe applied to ``dataset``."""
    g = _Graph()
    notes: list[str] = []
    cols = _columns_of(dataset)
    ds_id = dataset.id if dataset is not None else "none"
    current: dict[str, str] = {}
    for c in cols:
        current[c["name"]] = g.node(f"src:{ds_id}:{c['name']}", c["name"], "source", dtype=c["dtype"], dataset_id=ds_id)
    if dataset is None:
        notes.append("no_dataset")
    dropped: list[str] = []
    for step in steps or []:
        if not isinstance(step, dict) or step.get("enabled") is False:
            continue
        stype = str(step.get("type") or "step")
        sid = str(step.get("id") or stype)
        touched = [str(c) for c in (step.get("columns") or [])]
        if _is_drop(stype):
            for c in touched:
                if c in current:
                    dropped.append(c)
                    current.pop(c)
            continue
        if not touched:
            if stype not in ("train_test_split", "split"):
                notes.append(f"step_without_columns:{stype}")
            continue
        known = [c for c in touched if c in current]
        if len(known) < len(touched):
            notes.append(f"step_creates_columns:{stype}")
        if stype in COMBINERS and known:
            out = g.node(f"step:{sid}:{stype}", f"{stype}({', '.join(known[:4])}{'...' if len(known) > 4 else ''})", "derived", step=sid)
            for c in known:
                g.edge(current[c], out, stype)
                current.pop(c)
            current[f"{stype}:{sid}"] = out
            continue
        for c in known:
            out = g.node(f"step:{sid}:{c}", c, "derived", step=sid, step_type=stype)
            g.edge(current[c], out, stype)
            current[c] = out
    model = g.node(f"model:{label}", "prediction", "prediction")
    feature_names = [n for n in current if n != target]
    for n in feature_names:
        g.edge(current[n], model, "model_input")
    if target and target in current:
        lab = g.node(f"label:{label}", target, "label")
        g.edge(current[target], lab, "target")
    elif target:
        notes.append("target_not_in_dataset")
    return {
        "nodes": list(g.nodes.values()),
        "edges": g.edges,
        "inputs": feature_names,
        "dropped": dropped,
        "target": target,
        "dataset_id": dataset.id if dataset is not None else None,
        "notes": notes,
        "truncated": g.truncated,
    }


def for_version(db: Session, version: RegisteredModelVersion) -> dict[str, Any]:
    """Column lineage of a registered model version (via its run and recipe)."""
    run = db.get(Run, version.run_id) if version.run_id else None
    spec = db.get(PipelineSpec, run.pipeline_spec_id) if run is not None and run.pipeline_spec_id else None
    exp = db.get(Experiment, run.experiment_id) if run is not None else None
    ds = dataset_for(db, exp, spec, run)
    model = db.get(RegisteredModel, version.registered_model_id)
    label = f"{model.name if model else 'model'} v{version.version}"
    out = build(db, dataset=ds, steps=list(spec.steps_json or []) if spec is not None else [], target=exp.target if exp else None, label=label)
    if spec is None:
        out["notes"].append("no_recipe")
    out["model"] = {"version_id": version.id, "name": model.name if model else None, "version": version.version}
    out["spec_id"] = spec.id if spec is not None else None
    return out


def for_spec(db: Session, spec: PipelineSpec) -> dict[str, Any]:
    exp = db.get(Experiment, spec.experiment_id)
    ds = dataset_for(db, exp, spec, None)
    out = build(db, dataset=ds, steps=list(spec.steps_json or []), target=exp.target if exp else None, label=f"{spec.name} v{spec.version}")
    out["spec_id"] = spec.id
    return out


def impact_of_column(db: Session, workspace_id: str, data_source_id: str, column: str) -> dict[str, Any]:
    """Models and deployments that read ``column`` of a data source (it reaches their inputs)."""
    ds = db.get(DataSource, data_source_id)
    if ds is None or ds.workspace_id != workspace_id:
        return {"column": column, "models": [], "deployments": [], "specs": []}
    exps = db.scalars(
        select(Experiment)
        .join(Project, Project.id == Experiment.project_id)
        .where(Project.workspace_id == workspace_id, Experiment.data_source_id == data_source_id)
    ).all()
    specs_out: list[dict[str, Any]] = []
    models: dict[str, dict[str, Any]] = {}
    for exp in exps:
        specs = db.scalars(select(PipelineSpec).where(PipelineSpec.experiment_id == exp.id).limit(200)).all()
        for sp in specs:
            lin = for_spec(db, sp)
            hit = column in lin["inputs"] or any(n["name"] == column and n["stage"] in ("derived",) for n in lin["nodes"])
            if column == exp.target:
                hit = True
            if not hit:
                continue
            specs_out.append({"id": sp.id, "name": sp.name, "version": sp.version, "experiment_id": exp.id})
            for run in db.scalars(select(Run).where(Run.pipeline_spec_id == sp.id).limit(500)).all():
                for v in db.scalars(select(RegisteredModelVersion).where(RegisteredModelVersion.run_id == run.id)).all():
                    rm = db.get(RegisteredModel, v.registered_model_id)
                    models[v.id] = {"version_id": v.id, "model": rm.name if rm else None, "version": v.version, "status": v.status}
    deployments: list[dict[str, Any]] = []
    if models:
        for d in db.scalars(
            select(Deployment).where(Deployment.registered_model_version_id.in_(list(models)))
        ).all():
            deployments.append({"id": d.id, "slug": d.endpoint_slug, "status": d.status})
    return {"column": column, "specs": specs_out, "models": list(models.values()), "deployments": deployments}
