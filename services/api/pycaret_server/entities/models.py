"""Indexes of the existing ``lineage`` table (no new table): both directions are read by node.

Declared here, in the package's own module, so ``db/models.py`` stays untouched; the Alembic
revision ``b5fb209db1e8`` creates the same indexes on installed databases.
"""

from __future__ import annotations

from sqlalchemy import Index

from pycaret_server.db import Lineage

IX_LINEAGE_SOURCE = Index("ix_lineage_ws_source", Lineage.workspace_id, Lineage.source_kind, Lineage.source_id)
IX_LINEAGE_TARGET = Index("ix_lineage_ws_target", Lineage.workspace_id, Lineage.target_kind, Lineage.target_id)
