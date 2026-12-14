"""science-tools: stored runs, sweeps with their points, reports.

Revision ID: fcb25f86b2c5
Revises: 18ee2bef8677
Create Date: 2026-12-14 11:00:00.000000+00:00
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "fcb25f86b2c5"
down_revision = "18ee2bef8677"
branch_labels = None
depends_on = None

_TS = sa.DateTime(timezone=True)


def _base() -> list[sa.Column]:
    return [
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("created_at", _TS, nullable=False),
        sa.Column("updated_at", _TS, nullable=False),
    ]


def _ws() -> sa.Column:
    return sa.Column("workspace_id", sa.String(36), sa.ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False)


def _user() -> sa.Column:
    return sa.Column("created_by", sa.String(36), sa.ForeignKey("users.id", ondelete="SET NULL"))


def upgrade() -> None:
    op.create_table(
        "science_runs", *_base(), _ws(),
        sa.Column("tool", sa.String(64), nullable=False),
        sa.Column("area", sa.String(24), nullable=False),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("params", sa.JSON(), nullable=False),
        sa.Column("result", sa.JSON(), nullable=False),
        sa.Column("metrics", sa.JSON(), nullable=False),
        sa.Column("duration_ms", sa.Integer(), nullable=False),
        _user(),
        sa.Column("tracking_run_id", sa.String(36)),
    )
    op.create_index("ix_science_runs_workspace_id", "science_runs", ["workspace_id"])
    op.create_index("ix_science_runs_tool", "science_runs", ["tool"])
    op.create_index("ix_science_runs_ws_created", "science_runs", ["workspace_id", "created_at"])

    op.create_table(
        "science_sweeps", *_base(), _ws(),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("tool", sa.String(64), nullable=False),
        sa.Column("backend", sa.String(16), nullable=False),
        sa.Column("method", sa.String(16), nullable=False),
        sa.Column("axes", sa.JSON(), nullable=False),
        sa.Column("base_params", sa.JSON(), nullable=False),
        sa.Column("output_metric", sa.String(120)),
        sa.Column("seed", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("total", sa.Integer(), nullable=False),
        sa.Column("done", sa.Integer(), nullable=False),
        sa.Column("failed", sa.Integer(), nullable=False),
        sa.Column("cancel_requested", sa.Boolean(), nullable=False),
        _user(),
        sa.Column("finished_at", _TS),
        sa.Column("tracking_run_id", sa.String(36)),
    )
    op.create_index("ix_science_sweeps_workspace_id", "science_sweeps", ["workspace_id"])
    op.create_index("ix_science_sweeps_status", "science_sweeps", ["status"])

    op.create_table(
        "science_sweep_points", *_base(),
        sa.Column("sweep_id", sa.String(36), sa.ForeignKey("science_sweeps.id", ondelete="CASCADE"), nullable=False),
        sa.Column("idx", sa.Integer(), nullable=False),
        sa.Column("params", sa.JSON(), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("metrics", sa.JSON(), nullable=False),
        sa.Column("error", sa.JSON()),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("runner", sa.String(80)),
        sa.Column("agent_id", sa.String(36)),
        sa.Column("lease_expires_at", _TS),
        sa.UniqueConstraint("sweep_id", "idx", name="uq_science_sweep_point"),
    )
    op.create_index("ix_science_points_claim", "science_sweep_points", ["sweep_id", "status"])

    op.create_table(
        "science_reports", *_base(), _ws(),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("blocks", sa.JSON(), nullable=False),
        _user(),
    )
    op.create_index("ix_science_reports_workspace_id", "science_reports", ["workspace_id"])


def downgrade() -> None:
    op.drop_table("science_reports")
    op.drop_table("science_sweep_points")
    op.drop_table("science_sweeps")
    op.drop_table("science_runs")
