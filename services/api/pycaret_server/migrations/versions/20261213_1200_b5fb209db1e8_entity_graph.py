"""entity-graph: composite lineage indexes and, on Postgres, trigram indexes for global search.

Revision ID: b5fb209db1e8
Revises: a916cc235fe8
Create Date: 2026-12-13 12:00:00.000000+00:00

The lineage table is read by node (``workspace + kind + id``) in both directions. On Postgres the
``pg_trgm`` extension (shipped with every server, no Python dependency) lets the name searches of
the command palette use an index. Creating the extension needs rights some managed databases do
not give the application role: when it cannot be created the indexes are skipped and search falls
back to ``ILIKE``, which is correct, only slower on very large workspaces.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "b5fb209db1e8"
down_revision = "a916cc235fe8"
branch_labels = None
depends_on = None

LINEAGE_INDEXES = (
    ("ix_lineage_ws_source", ["workspace_id", "source_kind", "source_id"]),
    ("ix_lineage_ws_target", ["workspace_id", "target_kind", "target_id"]),
)
#: (table, column) pairs the global search matches by name.
TRIGRAM_COLUMNS = (
    ("data_sources", "name"),
    ("projects", "name"),
    ("experiments", "name"),
    ("registered_models", "name"),
    ("deployments", "endpoint_slug"),
    ("notebooks", "name"),
    ("feature_views", "name"),
    ("metric_definitions", "name"),
    ("model_packages", "name"),
    ("training_jobs", "name"),
    ("pipedag_pipelines", "name"),
    ("genai_prompts", "name"),
    ("llm_endpoints", "name"),
    ("ragops_pipelines", "name"),
    ("llm_eval_sets", "name"),
    ("ragops_eval_sets", "name"),
    ("tracking_dashboards", "name"),
    ("dashboards", "name"),
    ("saved_queries", "name"),
    ("report_schedules", "name"),
    ("agentrt_agents", "name"),
)


def _trgm_name(table: str, column: str) -> str:
    return f"ix_trgm_{table}_{column}"[:63]


def _existing_indexes(insp: sa.Inspector, table: str) -> set[str]:
    return {ix["name"] for ix in insp.get_indexes(table)}


def upgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    existing = _existing_indexes(insp, "lineage")
    for name, cols in LINEAGE_INDEXES:
        if name not in existing:
            op.create_index(name, "lineage", cols)
    if bind.dialect.name != "postgresql":
        return
    try:
        with bind.begin_nested():
            bind.execute(sa.text("CREATE EXTENSION IF NOT EXISTS pg_trgm"))
    except Exception:  # noqa: BLE001  no right to create it: search keeps working with ILIKE
        return
    for table, column in TRIGRAM_COLUMNS:
        if not insp.has_table(table) or column not in {c["name"] for c in insp.get_columns(table)}:
            continue
        op.execute(
            f'CREATE INDEX IF NOT EXISTS "{_trgm_name(table, column)}" ON "{table}" USING gin ("{column}" gin_trgm_ops)'
        )


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        for table, column in TRIGRAM_COLUMNS:
            op.execute(f'DROP INDEX IF EXISTS "{_trgm_name(table, column)}"')
    insp = sa.inspect(bind)
    existing = _existing_indexes(insp, "lineage")
    for name, _cols in reversed(LINEAGE_INDEXES):
        if name in existing:
            op.drop_index(name, table_name="lineage")
