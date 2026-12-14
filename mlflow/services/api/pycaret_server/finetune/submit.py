"""The seam between fine-tuning and the compute agents.

Fine-tuning needs one thing from the agent side: "run this command with this environment on
that GPU agent, fetch these inputs, send me progress and the final result". The generic custom
job protocol belongs to the deep-learning training work; until it is integrated this module
defines the interface and a default that stores the job as a ``Job`` row (``kind="agent_command"``,
``queue="agent"``) which that protocol claims.

Integration contract (call these from the agent protocol's heartbeat / finish handlers):

* ``service.record_progress(db, job_id, points)`` for lines the script prints as ``@@FT {json}``;
* ``service.record_result(db, job_id, result)`` with the parsed ``out/result.json``;
* ``service.record_failure(db, job_id, code, message)`` when the command exits non-zero.
``job_id`` is the ``Job.id`` returned by :meth:`JobSubmitter.submit` (the env also carries ``FT_JOB_ID``
with the fine-tune job id).
"""

from __future__ import annotations

from typing import Any, Protocol

from sqlalchemy.orm import Session

from pycaret_server.db import Job
from pycaret_server.finetune.spec import AgentJob


class JobSubmitter(Protocol):
    def submit(self, db: Session, *, workspace_id: str, agent_id: str, job: AgentJob, kind: str,
               correlation_id: str) -> str:
        """Queue ``job`` on the agent; returns the id of the queued job row."""

    def cancel(self, db: Session, job_id: str) -> None: ...


class DbJobSubmitter:
    """Default: a ``jobs`` row the agent protocol claims. Never runs anything in the server."""

    def submit(self, db: Session, *, workspace_id: str, agent_id: str, job: AgentJob, kind: str,
               correlation_id: str) -> str:
        row = Job(
            kind="agent_command",
            status="queued",
            queue="agent",
            agent_id=agent_id,
            correlation_id=correlation_id,
            max_attempts=1,
            payload={"workspace_id": workspace_id, "purpose": kind, "command": job.command, "env": job.env,
                     "inputs": job.inputs},
            requested_resources=job.resources,
        )
        db.add(row)
        db.flush()
        return row.id

    def cancel(self, db: Session, job_id: str) -> None:
        row = db.get(Job, job_id)
        if row is not None and row.status in ("queued", "running"):
            row.status = "cancelled"


_submitter: JobSubmitter = DbJobSubmitter()
_explicit = False


def get_submitter() -> JobSubmitter:
    from pycaret_server import seams

    seams.install()
    return _submitter


def set_submitter(s: JobSubmitter) -> JobSubmitter:
    """Replace the submitter (tests, operators); returns the previous one. Sticks over the
    integration default."""
    global _submitter, _explicit
    prev, _submitter = _submitter, s
    _explicit = True
    return prev


def install_default(s: JobSubmitter) -> None:
    """Integration default (INT21b: dltrain training jobs), unless one was set explicitly."""
    global _submitter
    if not _explicit:
        _submitter = s


def describe(job: AgentJob) -> dict[str, Any]:
    return {"command": job.command, "env": job.env, "inputs": job.inputs, "resources": job.resources}
