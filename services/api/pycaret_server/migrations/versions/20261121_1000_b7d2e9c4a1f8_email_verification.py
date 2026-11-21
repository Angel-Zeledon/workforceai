"""Email verification: users.email_verified_at + email_verification_tokens.

Revision ID: b7d2e9c4a1f8
Revises: e3b9d4f7a2c6
Create Date: 2026-11-21 10:00:00.000000+00:00

Every user that exists at upgrade time (the bootstrap admin, admin-era
accounts, sign-ups made before verification existed) is backfilled as
verified at its ``created_at``, so turning verification on never locks out
an existing account. Downgrade drops the column and the table.
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "b7d2e9c4a1f8"
down_revision = "e3b9d4f7a2c6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("users") as batch:
        batch.add_column(sa.Column("email_verified_at", sa.DateTime(timezone=True), nullable=True))
    op.execute(
        "UPDATE users SET email_verified_at = COALESCE(created_at, CURRENT_TIMESTAMP) "
        "WHERE email_verified_at IS NULL"
    )
    op.create_table(
        "email_verification_tokens",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "user_id",
            sa.String(length=36),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("email", sa.String(length=256), nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index(
        "ix_email_verification_tokens_user_id", "email_verification_tokens", ["user_id"]
    )
    op.create_index(
        "ix_email_verification_tokens_token_hash",
        "email_verification_tokens",
        ["token_hash"],
        unique=True,
    )


def downgrade() -> None:
    op.drop_index("ix_email_verification_tokens_token_hash", table_name="email_verification_tokens")
    op.drop_index("ix_email_verification_tokens_user_id", table_name="email_verification_tokens")
    op.drop_table("email_verification_tokens")
    with op.batch_alter_table("users") as batch:
        batch.drop_column("email_verified_at")
