"""The entity registry: every kind of thing a workspace holds, and how to find, name and open it.

One entry per kind (``data_source``, ``run``, ``deployment``, ``dashboard``...). The lineage graph,
the global search, the lineage side panel and the command palette all read this table, so a new
kind becomes searchable, linkable and clickable by adding one line here.

An entry says where the rows live (a lazily resolved model, so a kind whose package is not
installed is simply unavailable, never an import error), which columns name it, how the row finds
its workspace and project (directly or through a parent row), the web URL that opens it and the
workspace permission that lets a member see it.
"""

from __future__ import annotations

import importlib
import logging
import re
from dataclasses import dataclass, field
from typing import Any

log = logging.getLogger(__name__)

#: Longest ``kind`` / ``relation`` the ``lineage`` table stores.
KIND_MAX = 32
RELATION_RE = re.compile(r"^[a-z][a-z0-9_]{0,31}$")

#: Groups, in the order the UI lists them.
GROUPS = ("data", "ml", "serve", "work", "genai", "bi", "agent", "other")


@dataclass(frozen=True)
class EntityKind:
    """How one kind of entity is stored, named, scoped and opened."""

    kind: str
    group: str
    #: ``"module:Class"`` of the SQLAlchemy model, or ``None`` for a kind that only exists as edges.
    model: str | None = None
    #: Column shown as the name. ``None``: the row has no name, so it is labelled ``<kind> <id8>``.
    name_attr: str | None = "name"
    #: More columns searched for text (slug, description).
    extra_attrs: tuple[str, ...] = ()
    #: ``"{name} v{version}"`` style label built from these columns, when the name alone is not enough.
    label_fmt: str | None = None
    #: Column holding the workspace id. ``None``: reached through ``via`` or through the project.
    workspace_attr: str | None = "workspace_id"
    #: Column holding the project id (also used to hide rows of projects the caller cannot read).
    project_attr: str | None = None
    #: ``(fk column, parent kind)``: the row belongs to the workspace of its parent.
    via: tuple[str, str] | None = None
    #: Column holding the parent id used by the URL (a trial's run, a version's model).
    parent_attr: str | None = None
    #: URL template with ``{ws}``, ``{id}``, ``{project}``, ``{parent}``; ``None`` = no page of its own.
    url: str | None = None
    #: Workspace permission a member needs to see this kind (see ``authz.PERMISSIONS``).
    permission: str = "workspace.read"
    #: Offered in search by name. Kinds with thousands of rows (runs, trials) are found by id prefix only.
    searchable: bool = True
    #: A column that is set when the row is archived; archived rows are left out of search.
    archived_attr: str | None = None
    #: The kind is searched only by id prefix (and never by name).
    id_only: bool = False
    #: A boolean column that must be true for a row to be listed (only the latest feature view version).
    require_true: str | None = None
    #: Where the package that owns this kind is not part of every build: the kind is skipped when
    #: its model cannot be imported.
    optional: bool = False
    #: Extra static keywords (English + Spanish) a name search also matches. Unused for DB rows.
    aliases: tuple[str, ...] = field(default_factory=tuple)

    # ------------------------------------------------------------------ model access

    def cls(self) -> Any | None:
        """The model class, or ``None`` when this kind has no table or its package is absent."""
        if self.model is None:
            return None
        return _resolve(self.model)

    @property
    def available(self) -> bool:
        return self.model is None or self.cls() is not None

    def column(self, attr: str | None) -> Any | None:
        cls = self.cls()
        return getattr(cls, attr, None) if cls is not None and attr else None

    def url_for(
        self, workspace_id: str | None, ident: str, *, project_id: str | None = None, parent_id: str | None = None
    ) -> str | None:
        """The page that opens this entity, or ``None`` when the ids needed to build it are missing."""
        if not self.url or (not workspace_id and "{ws}" in self.url):
            return None
        values = {"ws": workspace_id or "", "id": ident, "project": project_id or "", "parent": parent_id or ""}
        for key in ("project", "parent"):
            if "{" + key + "}" in self.url and not values[key]:
                return None
        return self.url.format(**values)

    def label_for(self, ident: str, values: dict[str, Any]) -> str:
        """Display label from the selected column ``values`` (``name``, ``version``...)."""
        if self.label_fmt:
            try:
                text = self.label_fmt.format(**{k: ("" if v is None else v) for k, v in values.items()})
                if text.strip():
                    return text.strip()
            except (KeyError, IndexError, ValueError):
                pass
        name = values.get(self.name_attr) if self.name_attr else None
        if name:
            return str(name)
        return f"{self.kind} {ident[:8]}"


_CLASS_CACHE: dict[str, Any | None] = {}


def _resolve(path: str) -> Any | None:
    if path in _CLASS_CACHE:
        return _CLASS_CACHE[path]
    module, _, name = path.partition(":")
    cls: Any | None
    try:
        cls = getattr(importlib.import_module(module), name, None)
    except Exception:  # noqa: BLE001  a missing optional package must never break the graph
        log.debug("entity model %s is not available", path, exc_info=True)
        cls = None
    _CLASS_CACHE[path] = cls
    return cls


def reset_cache() -> None:
    """Forget resolved models (tests that install a fake model)."""
    _CLASS_CACHE.clear()


_P = "/workspaces/{ws}"

#: Every kind. Order: the order search groups are listed in.
_KINDS: tuple[EntityKind, ...] = (
    # ---- data
    EntityKind(
        "data_source", "data", "pycaret_server.db:DataSource", extra_attrs=("description",),
        url=_P + "/datasets/{id}",
    ),
    EntityKind(
        "dataset_version", "data", "pycaret_server.db:Dataset", label_fmt="{name} v{version}",
        parent_attr="data_source_id", url=_P + "/datasets/{parent}", searchable=False,
    ),
    EntityKind(
        "feature_view", "data", "pycaret_server.db:FeatureView", extra_attrs=("description",),
        label_fmt="{name} v{version}", project_attr="project_id", url=_P + "/feature-store?view={id}",
        require_true="is_latest",
    ),
    EntityKind(
        "training_set", "data", "pycaret_server.db:FeatureTrainingSet", project_attr="project_id",
        url=_P + "/feature-store?training_set={id}",
    ),
    EntityKind(
        "metric", "data", "pycaret_server.db:MetricDefinition", extra_attrs=("slug",),
        url=_P + "/settings/metrics", archived_attr="archived_at",
    ),
    EntityKind("scale_dataset", "data", None, name_attr=None, url=_P + "/datasets"),
    # w2-catalog: a column of a dataset (found by name and description) and a business glossary term.
    EntityKind(
        "catalog_column", "data", "pycaret_server.catalog.models:CatalogColumn", extra_attrs=("description",),
        label_fmt="{asset_name}.{name}", parent_attr="data_source_id", url=_P + "/catalog?asset={parent}&column={id}",
        require_true="present",
    ),
    EntityKind(
        "glossary_term", "data", "pycaret_server.catalog.models:GlossaryTerm", extra_attrs=("definition",),
        url=_P + "/catalog?tab=glossary&term={id}",
    ),
    # ---- machine learning
    EntityKind("project", "ml", "pycaret_server.db:Project", project_attr="id", url=_P + "/projects/{id}"),
    EntityKind(
        "experiment", "ml", "pycaret_server.db:Experiment", workspace_attr=None, project_attr="project_id",
        url=_P + "/projects/{project}/experiments/{id}",
    ),
    EntityKind(
        "pipeline_spec", "ml", "pycaret_server.db:PipelineSpec", workspace_attr=None,
        via=("experiment_id", "experiment"), label_fmt="{name} v{version}",
        url=_P + "/projects/{project}/pipeline-studio/{id}",
    ),
    EntityKind(
        "run", "ml", "pycaret_server.db:Run", name_attr=None, workspace_attr=None,
        via=("experiment_id", "experiment"), url="/runs/{id}", id_only=True,
    ),
    EntityKind(
        "trial", "ml", "pycaret_server.db:Trial", extra_attrs=("model_id",), parent_attr="run_id",
        url="/runs/{parent}/trials/{id}", id_only=True,
    ),
    EntityKind(
        "training_job", "ml", "pycaret_server.db:TrainingJob", project_attr="project_id",
        url=_P + "/projects/{project}/training-jobs/{id}",
    ),
    EntityKind(
        "hpo_study", "ml", "pycaret_server.db:HpoStudy", project_attr="project_id",
        url=_P + "/projects/{project}/optimization/{id}",
    ),
    EntityKind(
        "finetune_job", "ml", "pycaret_server.finetune.models:FinetuneJob",
        url=_P + "/models?tab=finetune&job={id}",
    ),
    EntityKind(
        "notebook", "ml", "pycaret_server.db:Notebook", extra_attrs=("path", "description"),
        project_attr="project_id", url=_P + "/projects/{project}/notebooks/{id}",
    ),
    EntityKind(
        "registered_model", "ml", "pycaret_server.db:RegisteredModel", project_attr="project_id",
        url=_P + "/models/{id}",
    ),
    EntityKind(
        "registered_model_version", "ml", "pycaret_server.db:RegisteredModelVersion", name_attr=None,
        workspace_attr=None, via=("registered_model_id", "registered_model"),
        parent_attr="registered_model_id", url=_P + "/models/{parent}?version={id}", searchable=False,
    ),
    EntityKind(
        "model_package", "ml", "pycaret_server.db:ModelPackage", url=_P + "/model-packages/{id}",
    ),
    EntityKind("pipeline", "ml", None, name_attr=None),
    EntityKind("external_model_version", "ml", None, name_attr=None),
    # ---- serving
    EntityKind(
        "deployment", "serve", "pycaret_server.db:Deployment", name_attr="endpoint_slug", url="/deployments/{id}",
    ),
    EntityKind(
        "batch_prediction", "serve", "pycaret_server.db:BatchPrediction", name_attr="input_filename",
        parent_attr="deployment_id", url="/deployments/{parent}", searchable=False,
    ),
    EntityKind("prediction_run", "serve", None, name_attr=None),
    # ---- workflows
    EntityKind(
        "workflow", "work", "pycaret_server.pipedag.models:PipedagPipeline", extra_attrs=("description",),
        url=_P + "/orchestration/{id}",
    ),
    EntityKind(
        "workflow_run", "work", "pycaret_server.pipedag.models:PipedagRun", name_attr=None,
        parent_attr="pipeline_id", url=_P + "/orchestration/{parent}?run={id}", id_only=True,
    ),
    # ---- generative AI
    EntityKind(
        "prompt", "genai", "pycaret_server.genai.models:GenaiPrompt", extra_attrs=("description",),
        url=_P + "/models?tab=prompts&prompt={id}",
    ),
    EntityKind(
        "prompt_version", "genai", "pycaret_server.genai.models:GenaiPromptVersion", name_attr=None,
        workspace_attr=None, via=("prompt_id", "prompt"), parent_attr="prompt_id",
        label_fmt="v{version}", url=_P + "/models?tab=prompts&prompt={parent}&version={id}", searchable=False,
    ),
    EntityKind(
        "llm_endpoint", "genai", "pycaret_server.llm_endpoints.models:LlmEndpoint",
        url=_P + "/models?tab=llms&endpoint={id}",
    ),
    EntityKind(
        "llm_eval_set", "genai", "pycaret_server.llm_eval.models:LlmEvalSet", extra_attrs=("description",),
        url=_P + "/models?tab=llms&eval_set={id}",
    ),
    EntityKind(
        "rag_index", "genai", "pycaret_server.ragops.models:RagPipeline", extra_attrs=("description",),
        url=_P + "/rag?pipeline={id}",
    ),
    EntityKind(
        "rag_eval_set", "genai", "pycaret_server.ragops.models:RagEvalSet", extra_attrs=("description",),
        url=_P + "/rag?eval_set={id}",
    ),
    # ---- analytics (BI): the packages of the analyst persona are optional seams
    EntityKind(
        "run_board", "bi", "pycaret_server.db:TrackingDashboard", extra_attrs=("description",),
        project_attr="project_id", url=_P + "/runs/charts/{id}",
    ),
    EntityKind(
        "tracking_report", "bi", "pycaret_server.db:TrackingReport", name_attr="title", project_attr="project_id",
        url=_P + "/reports/{id}",
    ),
    EntityKind(
        "dashboard", "bi", "pycaret_server.db:Dashboard", url=_P + "/dashboards/{id}", archived_attr="archived_at",
        optional=True,
    ),
    EntityKind(
        "query", "bi", "pycaret_server.db:SavedQuery", extra_attrs=("description",),
        url=_P + "/queries?query={id}", optional=True,
    ),
    EntityKind(
        "semantic_model", "bi", "pycaret_server.db:SemanticModel", extra_attrs=("slug", "description"),
        url=_P + "/semantic-models/{id}", archived_attr="archived_at", optional=True,
    ),
    EntityKind("report", "bi", "pycaret_server.db:ReportSchedule", url=_P + "/subscriptions?schedule={id}", optional=True),
    EntityKind("pivot", "bi", "pycaret_server.pivot.models:SavedPivot", url=_P + "/explore?pivot={id}", optional=True),
    # ---- agents
    EntityKind(
        "agent", "agent", "pycaret_server.agent_runtime.models:AgentRtAgent", extra_attrs=("description",),
        url=_P + "/agents/{id}", optional=True,
    ),
    EntityKind(
        "agent_version", "agent", "pycaret_server.agent_runtime.models:AgentRtVersion", name_attr=None,
        workspace_attr=None, via=("agent_id", "agent"), parent_attr="agent_id", label_fmt="v{version}",
        url=_P + "/agents/{parent}?version={id}", searchable=False, optional=True,
    ),
)

REGISTRY: dict[str, EntityKind] = {k.kind: k for k in _KINDS}


def kind_ids() -> tuple[str, ...]:
    return tuple(REGISTRY)


def get(kind: str) -> EntityKind | None:
    return REGISTRY.get(kind)


def require_kind(kind: str) -> EntityKind:
    spec = REGISTRY.get(kind)
    if spec is None:
        raise KeyError(kind)
    return spec


def searchable_kinds() -> list[EntityKind]:
    """Kinds whose rows can be listed from the registry (a model exists and is importable)."""
    return [k for k in _KINDS if k.model is not None and k.available and (k.searchable or k.id_only)]


def register(spec: EntityKind) -> None:
    """Add (or replace) a kind. For packages that bring their own kind at import time."""
    if len(spec.kind) > KIND_MAX or not RELATION_RE.match(spec.kind):
        raise ValueError(f"invalid entity kind {spec.kind!r}")
    REGISTRY[spec.kind] = spec
