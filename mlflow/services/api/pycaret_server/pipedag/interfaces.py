"""Thin seams to modules that live on parallel branches.

Each seam has a safe default so this branch works alone, and a ``set_*`` function
the owning module calls at import time to plug in the real implementation:

* :class:`ValidationBackend` - data-validation suites (DATAVAL).
* :class:`CustomJobBackend` - custom code jobs on compute agents (DLTRAIN).
* :class:`LineageSink` - the lineage graph (DATAVAL); the default writes ``lineage`` rows.
"""

from __future__ import annotations

import logging
from typing import Any, Protocol

from sqlalchemy.orm import Session

_log = logging.getLogger(__name__)


class BackendUnavailableError(RuntimeError):
    """The module a step needs is not installed on this server (``code`` for the API)."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


class ValidationBackend(Protocol):
    def run_suite(
        self, db: Session, workspace_id: str, suite_id: str, data_source_id: str
    ) -> dict[str, Any]:
        """``{"passed": bool, "summary": str, "report_id": str | None, "checks": [...]}``"""


class CustomJobBackend(Protocol):
    def submit(self, db: Session, workspace_id: str, spec: dict[str, Any]) -> str:
        """Queue ``spec`` (``repo_id, ref, entrypoint, args, agent_id, kind``) and return its id."""

    def poll(self, db: Session, external_id: str) -> dict[str, Any]:
        """``{"state": "queued|running|succeeded|failed", "output": {...}, "logs": str, "error": str}``"""

    def cancel(self, db: Session, external_id: str) -> None: ...


class LineageSink(Protocol):
    def edge(
        self,
        db: Session,
        workspace_id: str,
        source_kind: str,
        source_id: str,
        target_kind: str,
        target_id: str,
        relation: str,
        metadata: dict[str, Any] | None = None,
    ) -> None: ...


class _NoSuites:
    def run_suite(
        self, db: Session, workspace_id: str, suite_id: str, data_source_id: str
    ) -> dict[str, Any]:
        raise BackendUnavailableError(
            "pipeline_validation_unavailable",
            "validation suites are not available on this server; use the inline checks",
        )


class _NoCustomJobs:
    def submit(self, db: Session, workspace_id: str, spec: dict[str, Any]) -> str:
        raise BackendUnavailableError(
            "pipeline_custom_jobs_unavailable",
            "custom code jobs are not available on this server",
        )

    def poll(self, db: Session, external_id: str) -> dict[str, Any]:
        raise BackendUnavailableError(
            "pipeline_custom_jobs_unavailable",
            "custom code jobs are not available on this server",
        )

    def cancel(self, db: Session, external_id: str) -> None:
        return None


class _DefaultLineage:
    def edge(
        self,
        db: Session,
        workspace_id: str,
        source_kind: str,
        source_id: str,
        target_kind: str,
        target_id: str,
        relation: str,
        metadata: dict[str, Any] | None = None,
    ) -> None:
        from pycaret_server.api.connections import record_lineage

        record_lineage(
            db,
            workspace_id=workspace_id,
            source_kind=source_kind,
            source_id=source_id,
            target_kind=target_kind,
            target_id=target_id,
            relation=relation,
            metadata=metadata,
        )


_validation: ValidationBackend = _NoSuites()
_custom_jobs: CustomJobBackend = _NoCustomJobs()
_lineage: LineageSink = _DefaultLineage()
# Set once a backend was chosen explicitly (tests, operators): the integration defaults
# installed by ``pycaret_server.seams`` never replace an explicit choice.
_explicit: set[str] = set()


def set_validation_backend(backend: ValidationBackend | None) -> None:
    global _validation
    _validation = backend or _NoSuites()
    _explicit.add("validation")


def set_custom_job_backend(backend: CustomJobBackend | None) -> None:
    global _custom_jobs
    _custom_jobs = backend or _NoCustomJobs()
    _explicit.add("custom_jobs")


def install_defaults(
    *, validation: ValidationBackend | None = None, custom_jobs: CustomJobBackend | None = None
) -> None:
    """Integration defaults (INT21b): dataval suites and dltrain jobs, unless set explicitly."""
    global _validation, _custom_jobs
    if validation is not None and "validation" not in _explicit:
        _validation = validation
    if custom_jobs is not None and "custom_jobs" not in _explicit:
        _custom_jobs = custom_jobs


def _ensure_seams() -> None:
    try:
        from pycaret_server import seams

        seams.install()
    except Exception:  # noqa: BLE001 - the safe defaults above keep working
        _log.warning("integration seams could not be installed", exc_info=True)


def set_lineage_sink(sink: LineageSink | None) -> None:
    global _lineage
    _lineage = sink or _DefaultLineage()


def validation_backend() -> ValidationBackend:
    _ensure_seams()
    return _validation


def custom_job_backend() -> CustomJobBackend:
    _ensure_seams()
    return _custom_jobs


def lineage_sink() -> LineageSink:
    return _lineage
