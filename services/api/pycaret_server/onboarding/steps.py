"""What "done" means for each persona's first steps, read from real workspace state.

One COUNT query per step (bounded; nothing is loaded). A step is done when the
workspace holds what it asks for, whoever made it: nothing here is a manual tick.
The web app owns the wording, the icons and the routes; this module owns the keys and
the detection, so the two stay a single list (checked by the tests).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from pycaret_server.db import (
    Dashboard,
    DashboardShare,
    DataChatTurn,
    Deployment,
    DataSource,
    Experiment,
    FeatureView,
    ModelMonitor,
    PipelineSpec,
    PredictionSchedule,
    Project,
    RegisteredModel,
    Run,
)

PERSONAS: tuple[str, ...] = ("de", "ds", "da", "mle", "ae")

#: Pages that can offer a short tour (see the web app's ``onboarding/tours.ts``).
TOUR_IDS: tuple[str, ...] = (
    "datasets",
    "studio",
    "orchestration",
    "dashboards",
    "deployments",
    "models",
    "features",
    "prompts",
    "agents",
    "rag",
)


@dataclass
class Ctx:
    """What a detector may look at: the session, the workspace and the projects the caller can read."""

    db: Session
    workspace_id: str
    project_filter: list[Any]

    def count(self, stmt: Any) -> int:
        return int(self.db.scalar(select(func.count()).select_from(stmt.subquery())) or 0)


def _ws_count(model: Any, *extra: Any) -> Callable[[Ctx], int]:
    def run(c: Ctx) -> int:
        return c.count(select(model.id).where(model.workspace_id == c.workspace_id, *extra))

    return run


def _sum(*parts: Callable[[Ctx], int]) -> Callable[[Ctx], int]:
    return lambda c: sum(p(c) for p in parts)


def _runs(c: Ctx, *extra: Any) -> int:
    return c.count(
        select(Run.id)
        .join(Experiment, Run.experiment_id == Experiment.id)
        .join(Project, Experiment.project_id == Project.id)
        .where(*c.project_filter, *extra)
    )


def _specs(c: Ctx) -> int:
    return c.count(
        select(PipelineSpec.id)
        .join(Experiment, PipelineSpec.experiment_id == Experiment.id)
        .join(Project, Experiment.project_id == Project.id)
        .where(*c.project_filter)
    )


def _suites_and_contracts(c: Ctx) -> int:
    from pycaret_server.contracts.models import DataContract
    from pycaret_server.dataval.models import DataSuite

    return _ws_count(DataSuite)(c) + _ws_count(DataContract)(c)


def _transforms(c: Ctx) -> int:
    from pycaret_server.transforms.models import TransformModel

    return _ws_count(TransformModel)(c)


def _workflows(c: Ctx) -> int:
    from pycaret_server.pipedag.models import PipedagPipeline

    return _ws_count(PipedagPipeline)(c)


def _schedules(c: Ctx) -> int:
    from pycaret_server.db import ScheduledJob
    from pycaret_server.pipedag.models import PipedagTrigger

    return _ws_count(ScheduledJob)(c) + _ws_count(PipedagTrigger)(c)


def _pivots(c: Ctx) -> int:
    from pycaret_server.pivot.models import SavedPivot

    return _ws_count(SavedPivot)(c)


def _saved_queries(c: Ctx) -> int:
    from pycaret_server.db import SavedQuery

    return _ws_count(SavedQuery)(c)


def _endpoints(c: Ctx) -> int:
    from pycaret_server.llm_endpoints.models import LlmEndpoint

    return _ws_count(LlmEndpoint)(c)


def _prompts(c: Ctx) -> int:
    from pycaret_server.genai.models import GenaiPrompt

    return _ws_count(GenaiPrompt)(c)


def _traces(c: Ctx) -> int:
    from pycaret_server.genai.models import GenaiTrace

    return _ws_count(GenaiTrace)(c)


def _knowledge(c: Ctx) -> int:
    from pycaret_server.ragops.models import RagPipeline

    return _ws_count(RagPipeline)(c)


def _agents(c: Ctx) -> int:
    from pycaret_server.agent_runtime.models import AgentRtAgent

    return _ws_count(AgentRtAgent)(c)


def _evals(c: Ctx) -> int:
    from pycaret_server.agent_runtime.models import AgentRtEvalSet
    from pycaret_server.llm_eval.models import LlmEvalSet

    return _ws_count(LlmEvalSet)(c) + _ws_count(AgentRtEvalSet)(c)


#: persona -> ordered ``(step key, detector)``. Keys are the contract with the web app.
STEPS: dict[str, tuple[tuple[str, Callable[[Ctx], int]], ...]] = {
    "de": (
        ("source", _ws_count(DataSource)),
        ("check", _suites_and_contracts),
        ("transform", _transforms),
        ("workflow", _workflows),
        ("schedule", _schedules),
        ("features", _ws_count(FeatureView)),
    ),
    "ds": (
        ("dataset", _ws_count(DataSource)),
        ("pipeline", _specs),
        ("train", lambda c: _runs(c)),
        ("review", lambda c: _runs(c, Run.status == "succeeded")),
        ("register", _ws_count(RegisteredModel)),
    ),
    "da": (
        ("source", _ws_count(DataSource)),
        ("ask", _ws_count(DataChatTurn)),
        ("pivot", _sum(_pivots, _saved_queries)),
        ("dashboard", _ws_count(Dashboard, Dashboard.archived_at.is_(None))),
        ("share", _ws_count(DashboardShare)),
    ),
    "mle": (
        ("train", lambda c: _runs(c, Run.status == "succeeded")),
        ("register", _ws_count(RegisteredModel)),
        ("deploy", _ws_count(Deployment)),
        ("monitor", _ws_count(ModelMonitor)),
        ("automate", _ws_count(PredictionSchedule)),
    ),
    "ae": (
        ("endpoint", _endpoints),
        ("prompt", _prompts),
        ("knowledge", _knowledge),
        ("agent", _agents),
        ("evaluate", _evals),
        ("trace", _traces),
    ),
}

# Fail at import, not at the first request, when a persona has no steps.
assert set(STEPS) == set(PERSONAS)  # noqa: S101


def step_keys(persona: str) -> list[str]:
    return [k for k, _ in STEPS[persona]]


def detect(ctx: Ctx, persona: str) -> dict[str, int]:
    """``{step key: how many of what it asks for the workspace holds}``."""
    return {key: fn(ctx) for key, fn in STEPS[persona]}

