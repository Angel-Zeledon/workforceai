"""onboarding-personas: one person's guided-start state per workspace and persona.

Revision ID: 86b86dbb1d6b
Revises: 18ee2bef8677
Create Date: 2026-12-14 12:00:00.000000+00:00
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "86b86dbb1d6b"
down_revision = "18ee2bef8677"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "onboarding_states",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column(
            "workspace_id", sa.String(36), sa.ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("persona", sa.String(8), nullable=False),
        sa.Column("dismissed", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("skipped", sa.JSON(), nullable=False),
        sa.Column("tours", sa.JSON(), nullable=False),
        sa.Column("sample_pack", sa.JSON()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("user_id", "workspace_id", "persona", name="uq_onboarding_state"),
    )
    op.create_index("ix_onboarding_states_user_id", "onboarding_states", ["user_id"])
    op.create_index("ix_onboarding_states_workspace_id", "onboarding_states", ["workspace_id"])


def downgrade() -> None:
    op.drop_index("ix_onboarding_states_workspace_id", table_name="onboarding_states")
    op.drop_index("ix_onboarding_states_user_id", table_name="onboarding_states")
    op.drop_table("onboarding_states")
