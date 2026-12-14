"""Notebook servers, agent commands, usage, notebook versions and runs, CLI device sign-in.

Revision ID: n1b3d5f7a9c2
Revises: f7d2a4c6e8b1
Create Date: 2026-12-09 10:00:00.000000+00:00
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "n1b3d5f7a9c2"
down_revision = "f7d2a4c6e8b1"
branch_labels = None
depends_on = None


def _base() -> list[sa.Column]:
    return [
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    ]


def _fk(name: str, target: str, *, ondelete: str, nullable: bool, index: bool = True) -> sa.Column:
    return sa.Column(
        name,
        sa.String(length=36),
        sa.ForeignKey(target, ondelete=ondelete),
        nullable=nullable,
        index=index,
    )


def upgrade() -> None:
    op.create_table(
        "notebook_servers",
        *_base(),
        _fk("workspace_id", "workspaces.id", ondelete="CASCADE", nullable=False),
        _fk("user_id", "users.id", ondelete="CASCADE", nullable=False),
        sa.Column("name", sa.String(length=128), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False, index=True),
        sa.Column("runtime", sa.String(length=16), nullable=False),
        sa.Column("flavor", sa.String(length=16), nullable=False),
        sa.Column("size", sa.String(length=24), nullable=False),
        sa.Column("cpu", sa.Float(), nullable=False),
        sa.Column("memory_mb", sa.Integer(), nullable=False),
        sa.Column("gpu", sa.Integer(), nullable=False),
        sa.Column("access", sa.String(length=12), nullable=False),
        _fk("agent_id", "compute_agents.id", ondelete="SET NULL", nullable=True),
        sa.Column("image", sa.String(length=256)),
        sa.Column("handle", sa.String(length=128)),
        sa.Column("upstream", sa.String(length=128)),
        sa.Column("home_volume", sa.String(length=96), nullable=False),
        sa.Column("jupyter_token_enc", sa.Text()),
        sa.Column("api_key_id", sa.String(length=36), index=True),
        sa.Column("api_key_expires_at", sa.DateTime(timezone=True)),
        sa.Column("idle_timeout_seconds", sa.Integer(), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True)),
        sa.Column("last_activity_at", sa.DateTime(timezone=True)),
        sa.Column("metered_at", sa.DateTime(timezone=True)),
        sa.Column("stopped_at", sa.DateTime(timezone=True)),
        sa.Column("stop_reason", sa.String(length=24)),
        sa.Column("tunnel_seen_at", sa.DateTime(timezone=True)),
        sa.Column("error", sa.Text()),
    )
    op.create_table(
        "notebook_commands",
        *_base(),
        _fk("workspace_id", "workspaces.id", ondelete="CASCADE", nullable=False),
        _fk("agent_id", "compute_agents.id", ondelete="CASCADE", nullable=False),
        sa.Column("server_id", sa.String(length=36), index=True),
        sa.Column("run_id", sa.String(length=36), index=True),
        sa.Column("kind", sa.String(length=24), nullable=False),
        sa.Column("status", sa.String(length=10), nullable=False, index=True),
        sa.Column("payload_enc", sa.Text()),
        sa.Column("result", sa.JSON()),
        sa.Column("error", sa.Text()),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("claimed_at", sa.DateTime(timezone=True)),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
    )
    op.create_table(
        "notebook_usage",
        *_base(),
        _fk("workspace_id", "workspaces.id", ondelete="CASCADE", nullable=False),
        sa.Column("period", sa.String(length=7), nullable=False),
        sa.Column("seconds", sa.Float(), nullable=False),
        sa.Column("runs", sa.Integer(), nullable=False),
        sa.UniqueConstraint("workspace_id", "period", name="uq_notebook_usage_ws_period"),
    )
    op.create_table(
        "notebook_versions",
        sa.Column("id", sa.String(length=36), primary_key=True),
        _fk("notebook_id", "notebooks.id", ondelete="CASCADE", nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("object_uri", sa.String(length=1024), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("size_bytes", sa.Integer(), nullable=False),
        sa.Column("source", sa.String(length=12), nullable=False),
        sa.Column("message", sa.String(length=300)),
        _fk("created_by", "users.id", ondelete="SET NULL", nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("notebook_id", "version", name="uq_notebook_version"),
    )
    op.create_table(
        "notebook_runs",
        *_base(),
        _fk("workspace_id", "workspaces.id", ondelete="CASCADE", nullable=False),
        _fk("notebook_id", "notebooks.id", ondelete="CASCADE", nullable=False),
        sa.Column("version", sa.Integer()),
        _fk("agent_id", "compute_agents.id", ondelete="SET NULL", nullable=True),
        sa.Column("status", sa.String(length=12), nullable=False, index=True),
        sa.Column("trigger", sa.String(length=12), nullable=False),
        sa.Column("parameters", sa.JSON()),
        sa.Column("schedule_id", sa.String(length=36), index=True),
        sa.Column("output_uri", sa.String(length=1024)),
        sa.Column("output_sha256", sa.String(length=64)),
        sa.Column("output_bytes", sa.Integer()),
        sa.Column("error_cells", sa.Integer(), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True)),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
        sa.Column("duration_ms", sa.Float()),
        sa.Column("error", sa.Text()),
        _fk("created_by", "users.id", ondelete="SET NULL", nullable=True),
    )
    op.create_table(
        "device_authorizations",
        *_base(),
        sa.Column("device_hash", sa.String(length=64), nullable=False, unique=True, index=True),
        sa.Column("user_code", sa.String(length=12), nullable=False, unique=True, index=True),
        sa.Column("client_name", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=10), nullable=False, index=True),
        _fk("user_id", "users.id", ondelete="CASCADE", nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_polled_at", sa.DateTime(timezone=True)),
    )


def downgrade() -> None:
    for t in (
        "device_authorizations",
        "notebook_runs",
        "notebook_versions",
        "notebook_usage",
        "notebook_commands",
        "notebook_servers",
    ):
        op.drop_table(t)
