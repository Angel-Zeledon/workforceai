"""Seam between dashboards and saved queries (the SQL editor, a separate branch).

A panel may name a saved query (``saved_query_id``). Dashboards do not import the saved-query module:
that module (``api/queries.py``, registered at INT22b) registers a :class:`SavedQueryRunner` at import time (``register_runner``) and this file is
the only contract between the two. With no runner registered, such panels fail with a coded panel error
(``dashboard_saved_query_unavailable``) and every other panel keeps working.
"""

from __future__ import annotations

from typing import Any, Protocol


class SavedQueryRunner(Protocol):
    def run(
        self, db: Any, user: Any, workspace_id: str, query_id: str, *, limit: int, viewer: Any = None
    ) -> dict[str, Any]:
        """Run a saved query read-only; return ``{"columns": [...], "kinds": {col: kind}, "rows": [[...]]}``.

        ``viewer`` is the row-security viewer (bi-rls) of the person or embed token looking.

        ``kinds`` values are ``numeric`` | ``text`` | ``date`` | ``bool``. Must raise
        ``ApiError`` (never return partial data) when the query is missing or not allowed for ``user``.
        """


_runner: SavedQueryRunner | None = None

# ----------------------------------------------------------------------------- deployment KPIs
# A panel may also read a live number of a deployment (volume, latency, errors, drift, cost, outcomes):
# ``{"kpi_source": {"deployment_id", "measure", "days"}}``. ``pred_sink`` registers the runner; the
# measures are named here so a document can be checked without importing it.

KPI_MEASURES = (
    "volume",
    "requests",
    "errors",
    "error_rate",
    "latency_p50",
    "latency_p95",
    "drift_score",
    "drift_status",
    "cost",
    "outcomes",
    "outcome_positive_rate",
)
KPI_MAX_DAYS = 365


class KpiRunner(Protocol):
    def run(
        self, db: Any, user: Any, workspace_id: str, source: dict[str, Any], *, series: bool
    ) -> dict[str, Any]:
        """``{"columns", "kinds", "rows"}``: one ``[value]`` row, or ``[date, value]`` rows when ``series``.

        Must raise ``ApiError`` when the deployment is not in the workspace or not allowed for ``user``.
        """


_kpi_runner: KpiRunner | None = None


def register_kpi_runner(runner: KpiRunner | None) -> None:
    global _kpi_runner  # noqa: PLW0603
    _kpi_runner = runner


def get_kpi_runner() -> KpiRunner | None:
    if _kpi_runner is None:
        try:  # the runner registers itself on import
            import pycaret_server.pred_sink.kpis  # noqa: F401
        except ImportError:
            return None
    return _kpi_runner


def clean_kpi_source(raw: Any) -> dict[str, Any]:
    """The normalised ``kpi_source`` of a panel; ``ValueError`` with the offending key."""
    if not isinstance(raw, dict):
        raise ValueError("kpi_source: must be an object")
    extra = sorted(set(raw) - {"deployment_id", "measure", "days"})
    if extra:
        raise ValueError(f"kpi_source.{str(extra[0])[:30]}: unknown key")
    dep = raw.get("deployment_id")
    if not isinstance(dep, str) or not 1 <= len(dep) <= 64:
        raise ValueError("kpi_source.deployment_id: required")
    measure = raw.get("measure")
    if measure not in KPI_MEASURES:
        raise ValueError(f"kpi_source.measure: one of {KPI_MEASURES}")
    days = raw.get("days", 30)
    if isinstance(days, bool) or not isinstance(days, int) or not 1 <= days <= KPI_MAX_DAYS:
        raise ValueError(f"kpi_source.days: a whole number 1..{KPI_MAX_DAYS}")
    return {"deployment_id": dep, "measure": measure, "days": days}


def register_runner(runner: SavedQueryRunner | None) -> None:
    global _runner  # noqa: PLW0603
    _runner = runner


def get_runner() -> SavedQueryRunner | None:
    return _runner
