"""GenAI compatibility layer: protocol trace rows, assessments, prompt tags.

Revision ID: 6e7e7e2b9ea5
Revises: 18ee2bef8677
Create Date: 2026-12-14 12:00:00.000000+00:00
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "6e7e7e2b9ea5"
down_revision = "18ee2bef8677"  # re-chained over pred_sink when int22 moved on
branch_labels = None
depends_on = None


def _ts() -> list[sa.Column]:
    return [
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    ]


def upgrade() -> None:
    op.create_table(
        "genai_compat_traces",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("workspace_id", sa.String(36), sa.ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False),
        sa.Column("trace_pk", sa.String(36), sa.ForeignKey("genai_traces.id", ondelete="CASCADE"), nullable=False),
        sa.Column("experiment_id", sa.String(36), nullable=False),
        sa.Column("client_trace_id", sa.String(120), nullable=False),
        sa.Column("request_ms", sa.BigInteger(), nullable=False),
        sa.Column("execution_ms", sa.BigInteger()),
        sa.Column("state", sa.String(16), nullable=False),
        sa.Column("trace_metadata", sa.JSON()),
        sa.Column("tags", sa.JSON()),
        sa.Column("request_preview", sa.Text()),
        sa.Column("response_preview", sa.Text()),
        sa.Column("created_by", sa.String(36), sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.UniqueConstraint("trace_pk", name="uq_genai_compat_trace_pk"),
    )
    op.create_index("ix_genai_compat_traces_exp", "genai_compat_traces", ["experiment_id", "request_ms"])
    op.create_index("ix_genai_compat_traces_client", "genai_compat_traces", ["workspace_id", "client_trace_id"])
    op.create_table(
        "genai_compat_assessments",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("workspace_id", sa.String(36), sa.ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False),
        sa.Column("trace_pk", sa.String(36), sa.ForeignKey("genai_traces.id", ondelete="CASCADE"), nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("kind", sa.String(12), nullable=False),
        sa.Column("span_id", sa.String(16)),
        sa.Column("source_type", sa.String(24), nullable=False),
        sa.Column("source_id", sa.String(200)),
        sa.Column("value", sa.JSON()),
        sa.Column("error", sa.JSON()),
        sa.Column("rationale", sa.Text()),
        sa.Column("meta", sa.JSON()),
        sa.Column("valid", sa.Boolean(), nullable=False),
        sa.Column("overrides", sa.String(36)),
        sa.Column("created_by", sa.String(36), sa.ForeignKey("users.id", ondelete="SET NULL")),
        *_ts(),
    )
    op.create_index("ix_genai_compat_assess_trace", "genai_compat_assessments", ["trace_pk"])
    op.create_table(
        "genai_compat_tags",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("workspace_id", sa.String(36), sa.ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False),
        sa.Column("scope", sa.String(16), nullable=False),
        sa.Column("ref_id", sa.String(36), nullable=False),
        sa.Column("key", sa.String(250), nullable=False),
        sa.Column("value", sa.Text(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("scope", "ref_id", "key", name="uq_genai_compat_tag"),
    )
    op.create_index("ix_genai_compat_tags_workspace_id", "genai_compat_tags", ["workspace_id"])


def downgrade() -> None:
    op.drop_table("genai_compat_tags")
    op.drop_table("genai_compat_assessments")
    op.drop_table("genai_compat_traces")
