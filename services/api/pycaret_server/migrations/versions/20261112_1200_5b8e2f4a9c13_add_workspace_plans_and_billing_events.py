"""Add workspace plan columns and billing_events.

Revision ID: 5b8e2f4a9c13
Revises: 9d47bdd659bf
Create Date: 2026-11-12 12:00:00.000000+00:00

Additive. Existing workspaces get ``plan = 'free'``, which only matters once
an operator turns hosted billing on (both Stripe secrets set); with billing
off every workspace reports the unlimited ``self_hosted`` plan.
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "5b8e2f4a9c13"
down_revision = "9d47bdd659bf"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("workspaces") as batch:
        batch.add_column(
            sa.Column("plan", sa.String(length=16), nullable=False, server_default="free")
        )
        batch.add_column(sa.Column("plan_status", sa.String(length=32), nullable=True))
        batch.add_column(sa.Column("plan_updated_at", sa.DateTime(timezone=True), nullable=True))
        batch.add_column(sa.Column("stripe_customer_id", sa.String(length=64), nullable=True))
        batch.add_column(sa.Column("stripe_subscription_id", sa.String(length=64), nullable=True))
        batch.add_column(sa.Column("billing_event_created", sa.BigInteger(), nullable=True))
    op.create_index(
        "ix_workspaces_stripe_customer_id", "workspaces", ["stripe_customer_id"], unique=True
    )
    op.create_index(
        "ix_workspaces_stripe_subscription_id", "workspaces", ["stripe_subscription_id"]
    )

    op.create_table(
        "billing_events",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("event_id", sa.String(length=255), nullable=False),
        sa.Column("event_type", sa.String(length=128), nullable=False),
        sa.Column(
            "workspace_id",
            sa.String(length=36),
            sa.ForeignKey("workspaces.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )
    op.create_index("ix_billing_events_event_id", "billing_events", ["event_id"], unique=True)
    op.create_index("ix_billing_events_workspace_id", "billing_events", ["workspace_id"])


def downgrade() -> None:
    op.drop_index("ix_billing_events_workspace_id", table_name="billing_events")
    op.drop_index("ix_billing_events_event_id", table_name="billing_events")
    op.drop_table("billing_events")
    op.drop_index("ix_workspaces_stripe_subscription_id", table_name="workspaces")
    op.drop_index("ix_workspaces_stripe_customer_id", table_name="workspaces")
    with op.batch_alter_table("workspaces") as batch:
        batch.drop_column("billing_event_created")
        batch.drop_column("stripe_subscription_id")
        batch.drop_column("stripe_customer_id")
        batch.drop_column("plan_updated_at")
        batch.drop_column("plan_status")
        batch.drop_column("plan")
