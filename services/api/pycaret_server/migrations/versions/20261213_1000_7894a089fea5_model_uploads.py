"""Models trained elsewhere, uploaded to be served here.

Revision ID: 7894a089fea5
Revises: f7d2b4a6c8e1
Create Date: 2026-12-13 10:00:00.000000+00:00
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "7894a089fea5"
down_revision = "f7d2b4a6c8e1"
branch_labels = None
depends_on = None


def _fk(name: str, target: str, *, ondelete: str, nullable: bool) -> sa.Column:
    return sa.Column(
        name,
        sa.String(length=36),
        sa.ForeignKey(target, ondelete=ondelete),
        nullable=nullable,
        index=True,
    )


def upgrade() -> None:
    op.create_table(
        "model_uploads",
        sa.Column("id", sa.String(length=36), primary_key=True),
        _fk("workspace_id", "workspaces.id", ondelete="CASCADE", nullable=False),
        _fk("created_by", "users.id", ondelete="SET NULL", nullable=True),
        sa.Column("filename", sa.String(length=255), nullable=False),
        sa.Column("format", sa.String(length=32), nullable=False),
        sa.Column("size_bytes", sa.BigInteger(), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("artifact_uri", sa.String(length=1024), nullable=False),
        sa.Column("onnx_uri", sa.String(length=1024)),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("error_code", sa.String(length=64)),
        sa.Column("report", sa.JSON()),
        sa.Column("sample", sa.JSON()),
        _fk("pipeline_id", "pipelines.id", ondelete="SET NULL", nullable=True),
        _fk(
            "registered_model_version_id",
            "registered_model_versions.id",
            ondelete="SET NULL",
            nullable=True,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_model_uploads_ws_created", "model_uploads", ["workspace_id", "created_at"])


def downgrade() -> None:
    op.drop_index("ix_model_uploads_ws_created", table_name="model_uploads")
    op.drop_table("model_uploads")
