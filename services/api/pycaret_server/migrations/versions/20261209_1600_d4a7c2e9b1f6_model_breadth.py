"""Model breadth: custom model metrics, bring-your-own estimators, vision fine-tunes, bias mitigations.

Revision ID: d4a7c2e9b1f6
Revises: n1b3d5f7a9c2
Create Date: 2026-12-09 16:00:00.000000+00:00
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "d4a7c2e9b1f6"
down_revision = "n1b3d5f7a9c2"
branch_labels = None
depends_on = None


def _base() -> list[sa.Column]:
    return [
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    ]


def _ws() -> sa.Column:
    return sa.Column(
        "workspace_id", sa.String(length=36), sa.ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )


def _user() -> sa.Column:
    return sa.Column("created_by", sa.String(length=36), sa.ForeignKey("users.id", ondelete="SET NULL"), index=True)


def upgrade() -> None:
    op.create_table(
        "model_metrics",
        *_base(),
        _ws(),
        sa.Column("name", sa.String(length=40), nullable=False),
        sa.Column("description", sa.String(length=400)),
        sa.Column("kind", sa.String(length=12), nullable=False),
        sa.Column("task", sa.String(length=16), nullable=False),
        sa.Column("expression", sa.String(length=320)),
        sa.Column("entrypoint", sa.String(length=200)),
        sa.Column("environment_id", sa.String(length=36)),
        sa.Column("greater_is_better", sa.Boolean(), nullable=False),
        sa.Column("target", sa.String(length=8), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("last_check", sa.JSON()),
        sa.Column("archived_at", sa.DateTime(timezone=True)),
        _user(),
        sa.UniqueConstraint("workspace_id", "name", name="uq_model_metric_name"),
    )
    op.create_table(
        "byo_estimators",
        *_base(),
        _ws(),
        sa.Column("name", sa.String(length=40), nullable=False),
        sa.Column("display_name", sa.String(length=80)),
        sa.Column("description", sa.String(length=400)),
        sa.Column("task", sa.String(length=16), nullable=False),
        sa.Column("entrypoint", sa.String(length=200), nullable=False),
        sa.Column("environment_id", sa.String(length=36)),
        sa.Column("package_id", sa.String(length=36)),
        sa.Column("default_params", sa.JSON(), nullable=False),
        sa.Column("tune_grid", sa.JSON(), nullable=False),
        sa.Column("last_check", sa.JSON()),
        sa.Column("archived_at", sa.DateTime(timezone=True)),
        _user(),
        sa.UniqueConstraint("workspace_id", "name", name="uq_byo_estimator_name"),
    )
    op.create_table(
        "vision_finetunes",
        *_base(),
        _ws(),
        sa.Column("project_id", sa.String(length=36), nullable=False, index=True),
        sa.Column("name", sa.String(length=128), nullable=False),
        sa.Column("task", sa.String(length=16), nullable=False),
        sa.Column("base_model", sa.String(length=80), nullable=False),
        sa.Column("status", sa.String(length=12), nullable=False, index=True),
        sa.Column("config", sa.JSON(), nullable=False),
        sa.Column("training_job_id", sa.String(length=36), index=True),
        sa.Column("progress", sa.JSON()),
        sa.Column("result", sa.JSON()),
        sa.Column("error_code", sa.String(length=64)),
        sa.Column("error", sa.Text()),
        _user(),
    )
    op.create_table(
        "fairness_mitigations",
        *_base(),
        _ws(),
        sa.Column("trial_id", sa.String(length=36), nullable=False, index=True),
        sa.Column("new_trial_id", sa.String(length=36), index=True),
        sa.Column("method", sa.String(length=24), nullable=False),
        sa.Column("criterion", sa.String(length=24)),
        sa.Column("attribute", sa.JSON(), nullable=False),
        sa.Column("result", sa.JSON(), nullable=False),
        _user(),
    )


def downgrade() -> None:
    for table in ("fairness_mitigations", "vision_finetunes", "byo_estimators", "model_metrics"):
        op.drop_table(table)
