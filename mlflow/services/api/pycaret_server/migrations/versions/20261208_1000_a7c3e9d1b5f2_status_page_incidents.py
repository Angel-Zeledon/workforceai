"""Status page: latency/degraded columns on status samples, incidents + updates.

Revision ID: a7c3e9d1b5f2
Revises: f7d3b9a5c1e8
Create Date: 2026-12-08 10:00:00.000000+00:00
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "a7c3e9d1b5f2"
down_revision = "f7d3b9a5c1e8"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("status_samples") as batch:
        batch.add_column(sa.Column("degraded", sa.Integer(), nullable=False, server_default="0"))
        batch.add_column(
            sa.Column("latency_ms_sum", sa.Integer(), nullable=False, server_default="0")
        )
        batch.add_column(
            sa.Column("latency_ms_max", sa.Integer(), nullable=False, server_default="0")
        )
        batch.add_column(sa.Column("last_state", sa.String(length=12)))
        batch.add_column(sa.Column("last_latency_ms", sa.Integer()))
        batch.add_column(sa.Column("last_at", sa.DateTime(timezone=True)))
    op.create_table(
        "status_incidents",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("title_en", sa.String(length=160), nullable=False),
        sa.Column("title_es", sa.String(length=160), nullable=False),
        sa.Column("impact", sa.String(length=12), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("components", sa.JSON(), nullable=False),
        sa.Column("resolved_at", sa.DateTime(timezone=True)),
        sa.Column("created_by_id", sa.String(length=36)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_status_incidents_status", "status_incidents", ["status"])
    op.create_table(
        "status_incident_updates",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column(
            "incident_id",
            sa.String(length=36),
            sa.ForeignKey("status_incidents.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("message_en", sa.String(length=1000), nullable=False),
        sa.Column("message_es", sa.String(length=1000), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "ix_status_incident_updates_incident_id", "status_incident_updates", ["incident_id"]
    )


def downgrade() -> None:
    op.drop_index("ix_status_incident_updates_incident_id", table_name="status_incident_updates")
    op.drop_table("status_incident_updates")
    op.drop_index("ix_status_incidents_status", table_name="status_incidents")
    op.drop_table("status_incidents")
    with op.batch_alter_table("status_samples") as batch:
        batch.drop_column("last_at")
        batch.drop_column("last_latency_ms")
        batch.drop_column("last_state")
        batch.drop_column("latency_ms_max")
        batch.drop_column("latency_ms_sum")
        batch.drop_column("degraded")
