"""GenAI ops: online evaluation rules may use a heuristic judge (no model call).

Adds ``kind`` (``llm`` | ``heuristic``), ``heuristic`` (which check) and ``heuristic_param``
(its parameter) to ``genai_online_rules``. Existing rows are LLM rules.

Revision ID: 669f2c9722ec
Revises: a4d9e2c7f1b8
Create Date: 2026-12-09 14:00:00.000000+00:00
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "669f2c9722ec"
down_revision = "a4d9e2c7f1b8"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("genai_online_rules") as batch:
        batch.add_column(
            sa.Column("kind", sa.String(length=10), nullable=False, server_default="llm")
        )
        batch.add_column(sa.Column("heuristic", sa.String(length=24)))
        batch.add_column(sa.Column("heuristic_param", sa.String(length=300)))


def downgrade() -> None:
    with op.batch_alter_table("genai_online_rules") as batch:
        batch.drop_column("heuristic_param")
        batch.drop_column("heuristic")
        batch.drop_column("kind")
