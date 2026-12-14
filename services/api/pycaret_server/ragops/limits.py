"""Volume caps of the RAG / agent-evaluation features (evaluation accounts have lower ones)."""

from __future__ import annotations

from dataclasses import asdict, dataclass

from sqlalchemy.orm import Session

from pycaret_server.billing import plans
from pycaret_server.config import get_settings


@dataclass(frozen=True)
class Caps:
    pipelines: int
    documents_per_pipeline: int
    chunks_per_pipeline: int
    eval_items: int
    sim_turns: int
    sim_scenarios: int
    judge_sessions: int
    active_runs: int
    judge_budget_usd: float

    def as_dict(self) -> dict[str, float | int]:
        return asdict(self)


#: Ceilings of an evaluation account (every feature stays on; only the volume is capped).
EVALUATION = {
    "pipelines": 3,
    "documents_per_pipeline": 30,
    "chunks_per_pipeline": 3000,
    "eval_items": 50,
    "sim_turns": 6,
    "sim_scenarios": 5,
    "judge_sessions": 25,
    "active_runs": 1,
    "judge_budget_usd": 1.0,
}


def caps_for(db: Session, workspace_id: str) -> Caps:
    s = get_settings()
    server = {
        "pipelines": s.ragops_max_pipelines,
        "documents_per_pipeline": s.ragops_max_documents_pipeline,
        "chunks_per_pipeline": s.ragops_max_chunks_pipeline,
        "eval_items": s.ragops_max_eval_items,
        "sim_turns": s.ragops_max_sim_turns,
        "sim_scenarios": s.ragops_max_sim_scenarios,
        "judge_sessions": s.ragops_max_judge_sessions,
        "active_runs": 4,
        "judge_budget_usd": 20.0,
    }
    _plan, limits = plans._workspace_limits(db, workspace_id)
    if limits is not None:
        server = {k: min(v, EVALUATION[k]) for k, v in server.items()}
    return Caps(**server)
