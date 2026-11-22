"""ONVO Pay billing: workspace ONVO subscription columns + billing_payments.

Revision ID: d4e8a2c6f1b3
Revises: d5b8a3c7e2f4
Create Date: 2026-11-22 14:00:00.000000+00:00

Adds the ONVO customer / subscription state to ``workspaces`` (all nullable,
``onvo_cancel_at_period_end`` defaults to false) and ``billing_payments``,
the receipts list, unique on ``provider_ref`` so a payment is recorded once.
Downgrade drops the table and the columns.
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "d4e8a2c6f1b3"
down_revision = "d5b8a3c7e2f4"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("workspaces") as batch:
        batch.add_column(sa.Column("onvo_customer_id", sa.String(length=64), nullable=True))
        batch.add_column(sa.Column("onvo_subscription_id", sa.String(length=64), nullable=True))
        batch.add_column(sa.Column("onvo_subscription_status", sa.String(length=32), nullable=True))
        batch.add_column(
            sa.Column("onvo_subscription_updated_at", sa.DateTime(timezone=True), nullable=True)
        )
        batch.add_column(sa.Column("onvo_period_end", sa.DateTime(timezone=True), nullable=True))
        batch.add_column(
            sa.Column(
                "onvo_cancel_at_period_end",
                sa.Boolean(),
                nullable=False,
                server_default=sa.false(),
            )
        )
        batch.add_column(
            sa.Column("onvo_checkout_created_at", sa.DateTime(timezone=True), nullable=True)
        )
    op.create_index(
        "ix_workspaces_onvo_customer_id", "workspaces", ["onvo_customer_id"], unique=True
    )
    op.create_index("ix_workspaces_onvo_subscription_id", "workspaces", ["onvo_subscription_id"])

    op.create_table(
        "billing_payments",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "workspace_id",
            sa.String(length=36),
            sa.ForeignKey("workspaces.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("provider", sa.String(length=16), nullable=False),
        sa.Column("provider_ref", sa.String(length=255), nullable=False),
        sa.Column("subscription_id", sa.String(length=64), nullable=True),
        sa.Column("plan", sa.String(length=16), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("amount_minor", sa.BigInteger(), nullable=True),
        sa.Column("currency", sa.String(length=8), nullable=True),
        sa.Column("paid_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("period_end", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index(
        "ix_billing_payments_provider_ref", "billing_payments", ["provider_ref"], unique=True
    )
    op.create_index("ix_billing_payments_workspace_id", "billing_payments", ["workspace_id"])


def downgrade() -> None:
    op.drop_index("ix_billing_payments_workspace_id", table_name="billing_payments")
    op.drop_index("ix_billing_payments_provider_ref", table_name="billing_payments")
    op.drop_table("billing_payments")
    op.drop_index("ix_workspaces_onvo_subscription_id", table_name="workspaces")
    op.drop_index("ix_workspaces_onvo_customer_id", table_name="workspaces")
    with op.batch_alter_table("workspaces") as batch:
        batch.drop_column("onvo_checkout_created_at")
        batch.drop_column("onvo_cancel_at_period_end")
        batch.drop_column("onvo_period_end")
        batch.drop_column("onvo_subscription_updated_at")
        batch.drop_column("onvo_subscription_status")
        batch.drop_column("onvo_subscription_id")
        batch.drop_column("onvo_customer_id")
