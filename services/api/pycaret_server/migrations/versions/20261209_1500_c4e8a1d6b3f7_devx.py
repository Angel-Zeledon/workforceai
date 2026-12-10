"""Code-first developer workflow: image digest per training job, environment builds, SSH on notebook servers.

Adds ``training_jobs.image_digest`` / ``image_ref`` / ``image_source``, the table
``training_environment_builds`` and ``notebook_servers.ssh_enabled``. Reversible.

Revision ID: c4e8a1d6b3f7
Revises: n1b3d5f7a9c2
Create Date: 2026-12-09 15:00:00.000000+00:00
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "c4e8a1d6b3f7"
down_revision = "n1b3d5f7a9c2"
branch_labels = None
depends_on = None


def _fk(name: str, target: str, ondelete: str, nullable: bool = True) -> sa.Column:
    return sa.Column(name, sa.String(length=36), sa.ForeignKey(target, ondelete=ondelete), nullable=nullable)


def upgrade() -> None:
    with op.batch_alter_table("training_jobs") as b:
        b.add_column(sa.Column("image_digest", sa.String(length=160), nullable=True))
        b.add_column(sa.Column("image_ref", sa.String(length=255), nullable=True))
        b.add_column(sa.Column("image_source", sa.String(length=16), nullable=True))
        b.create_index("ix_training_jobs_image_digest", ["image_digest"])
    with op.batch_alter_table("notebook_servers") as b:
        b.add_column(sa.Column("ssh_enabled", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.create_table(
        "training_environment_builds",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        _fk("workspace_id", "workspaces.id", "CASCADE", nullable=False),
        _fk("environment_id", "training_environments.id", "CASCADE", nullable=False),
        _fk("agent_id", "compute_agents.id", "SET NULL"),
        sa.Column("spec_hash", sa.String(length=64), nullable=False),
        sa.Column("image_ref", sa.String(length=255), nullable=False),
        sa.Column("image_digest", sa.String(length=160), nullable=False),
        sa.Column("source", sa.String(length=16), nullable=False, server_default="built"),
        sa.Column("base_image", sa.String(length=255), nullable=True),
        sa.Column("build_seconds", sa.Float(), nullable=True),
        sa.Column("size_bytes", sa.BigInteger(), nullable=True),
        sa.Column("use_count", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("environment_id", "agent_id", "image_digest", name="uq_training_env_build"),
    )
    for col in ("workspace_id", "environment_id", "agent_id", "spec_hash", "image_digest"):
        op.create_index(f"ix_training_environment_builds_{col}", "training_environment_builds", [col])


def downgrade() -> None:
    op.drop_table("training_environment_builds")
    with op.batch_alter_table("notebook_servers") as b:
        b.drop_column("ssh_enabled")
    with op.batch_alter_table("training_jobs") as b:
        b.drop_index("ix_training_jobs_image_digest")
        b.drop_column("image_digest")
        b.drop_column("image_ref")
        b.drop_column("image_source")
