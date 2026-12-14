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


def register_runner(runner: SavedQueryRunner | None) -> None:
    global _runner  # noqa: PLW0603
    _runner = runner


def get_runner() -> SavedQueryRunner | None:
    return _runner
