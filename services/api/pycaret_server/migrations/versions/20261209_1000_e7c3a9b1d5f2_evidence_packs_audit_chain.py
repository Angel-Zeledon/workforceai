"""Evidence packs and a tamper-evident audit log (hash chain).

Adds ``audit_logs.chain_scope / chain_actor / chain_seq / prev_hash / entry_hash`` (NULL for rows
written before this migration: the chain starts at the first new row, no backfill) with a unique
``(chain_scope, chain_seq)`` index, and the ``evidence_packs`` table. Reversible.

Revision ID: e7c3a9b1d5f2
Revises: f1a3c5e7b9d2
Create Date: 2026-12-09 10:00:00.000000+00:00
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "e7c3a9b1d5f2"
down_revision = "f1a3c5e7b9d2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("audit_logs") as batch:
        batch.add_column(sa.Column("chain_scope", sa.String(length=36), nullable=True))
        batch.add_column(sa.Column("chain_actor", sa.String(length=36), nullable=True))
        batch.add_column(sa.Column("chain_seq", sa.Integer(), nullable=True))
        batch.add_column(sa.Column("prev_hash", sa.String(length=64), nullable=True))
        batch.add_column(sa.Column("entry_hash", sa.String(length=64), nullable=True))
        batch.create_index("ix_audit_logs_chain", ["chain_scope", "chain_seq"], unique=True)

    op.create_table(
        "evidence_packs",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column(
            "workspace_id",
            sa.String(length=36),
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "deployment_id",
            sa.String(length=36),
            sa.ForeignKey("deployments.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("pipeline_id", sa.String(length=36)),
        sa.Column("period_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("period_end", sa.DateTime(timezone=True), nullable=False),
        sa.Column("lang", sa.String(length=2), nullable=False, server_default="en"),
        sa.Column("status", sa.String(length=12), nullable=False, server_default="queued"),
        sa.Column("job_id", sa.String(length=36)),
        sa.Column("stored_path", sa.String(length=1024)),
        sa.Column("size_bytes", sa.Integer()),
        sa.Column("sha256", sa.String(length=64)),
        sa.Column("manifest_sha256", sa.String(length=64)),
        sa.Column("key_id", sa.String(length=16)),
        sa.Column("file_count", sa.Integer()),
        sa.Column("chain_head", sa.JSON()),
        sa.Column("providers", sa.JSON()),
        sa.Column("error_code", sa.String(length=64)),
        sa.Column("requested_by", sa.String(length=36), sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("started_at", sa.DateTime(timezone=True)),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_evidence_packs_workspace_id", "evidence_packs", ["workspace_id"])
    op.create_index("ix_evidence_packs_deployment_id", "evidence_packs", ["deployment_id"])
    op.create_index("ix_evidence_packs_status", "evidence_packs", ["status"])


def downgrade() -> None:
    op.drop_index("ix_evidence_packs_status", table_name="evidence_packs")
    op.drop_index("ix_evidence_packs_deployment_id", table_name="evidence_packs")
    op.drop_index("ix_evidence_packs_workspace_id", table_name="evidence_packs")
    op.drop_table("evidence_packs")
    with op.batch_alter_table("audit_logs") as batch:
        batch.drop_index("ix_audit_logs_chain")
        batch.drop_column("entry_hash")
        batch.drop_column("prev_hash")
        batch.drop_column("chain_seq")
        batch.drop_column("chain_actor")
        batch.drop_column("chain_scope")
