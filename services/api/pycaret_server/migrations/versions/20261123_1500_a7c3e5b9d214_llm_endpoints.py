"""LLM endpoints: providers, endpoint aliases, price overrides, usage metadata.

Revision ID: a7c3e5b9d214
Revises: f2a6d8c4b1e9
Create Date: 2026-11-23 15:00:00.000000+00:00
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "a7c3e5b9d214"
down_revision = "f2a6d8c4b1e9"
branch_labels = None
depends_on = None


def _ts() -> list[sa.Column]:
    return [
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    ]


def upgrade() -> None:
    # The provider FKs of llm_endpoints deliberately have no ON DELETE action (NO ACTION is
    # checked at the end of the statement): Postgres checks RESTRICT immediately, which
    # would fail a workspace delete that removes providers before endpoints.
    op.create_table(
        "llm_providers",
        sa.Column("id", sa.String(length=36), primary_key=True),
        *_ts(),
        sa.Column(
            "workspace_id",
            sa.String(length=36),
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("name", sa.String(length=64), nullable=False),
        sa.Column("kind", sa.String(length=24), nullable=False),
        sa.Column("protocol", sa.String(length=16), nullable=False),
        sa.Column("base_url", sa.String(length=512), nullable=False),
        sa.Column("api_key_encrypted", sa.Text()),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column(
            "created_by", sa.String(length=36), sa.ForeignKey("users.id", ondelete="SET NULL")
        ),
        sa.UniqueConstraint("workspace_id", "name", name="uq_llm_provider_name"),
    )
    op.create_index("ix_llm_providers_workspace_id", "llm_providers", ["workspace_id"])

    op.create_table(
        "llm_endpoints",
        sa.Column("id", sa.String(length=36), primary_key=True),
        *_ts(),
        sa.Column(
            "workspace_id",
            sa.String(length=36),
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("name", sa.String(length=64), nullable=False),
        sa.Column(
            "primary_provider_id",
            sa.String(length=36),
            sa.ForeignKey("llm_providers.id"),
            nullable=False,
        ),
        sa.Column("primary_model", sa.String(length=160), nullable=False),
        sa.Column(
            "fallback_provider_id",
            sa.String(length=36),
            sa.ForeignKey("llm_providers.id"),
        ),
        sa.Column("fallback_model", sa.String(length=160)),
        sa.Column("monthly_budget_micro", sa.BigInteger()),
        sa.Column("max_output_tokens", sa.Integer(), nullable=False),
        sa.Column("rate_limit_per_min", sa.Integer()),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("period_key", sa.String(length=7), nullable=False),
        sa.Column("spent_micro", sa.BigInteger(), nullable=False),
        sa.Column("reserved_micro", sa.BigInteger(), nullable=False),
        sa.Column(
            "created_by", sa.String(length=36), sa.ForeignKey("users.id", ondelete="SET NULL")
        ),
        sa.UniqueConstraint("workspace_id", "name", name="uq_llm_endpoint_name"),
    )
    op.create_index("ix_llm_endpoints_workspace_id", "llm_endpoints", ["workspace_id"])

    op.create_table(
        "llm_prices",
        sa.Column("id", sa.String(length=36), primary_key=True),
        *_ts(),
        sa.Column(
            "workspace_id",
            sa.String(length=36),
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("model", sa.String(length=160), nullable=False),
        sa.Column("input_per_mtok", sa.Float(), nullable=False),
        sa.Column("output_per_mtok", sa.Float(), nullable=False),
        sa.UniqueConstraint("workspace_id", "model", name="uq_llm_price_model"),
    )
    op.create_index("ix_llm_prices_workspace_id", "llm_prices", ["workspace_id"])

    op.create_table(
        "llm_usage",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column(
            "workspace_id",
            sa.String(length=36),
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "endpoint_id",
            sa.String(length=36),
            sa.ForeignKey("llm_endpoints.id", ondelete="SET NULL"),
        ),
        sa.Column("endpoint_name", sa.String(length=64), nullable=False),
        sa.Column(
            "api_key_id",
            sa.String(length=36),
            sa.ForeignKey("api_keys.id", ondelete="SET NULL"),
        ),
        sa.Column(
            "user_id", sa.String(length=36), sa.ForeignKey("users.id", ondelete="SET NULL")
        ),
        sa.Column("request_id", sa.String(length=40), nullable=False),
        sa.Column("model", sa.String(length=160), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("stream", sa.Boolean(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("http_status", sa.Integer(), nullable=False),
        sa.Column("error_code", sa.String(length=48)),
        sa.Column("input_tokens", sa.Integer(), nullable=False),
        sa.Column("output_tokens", sa.Integer(), nullable=False),
        sa.Column("estimated", sa.Boolean(), nullable=False),
        sa.Column("cost_micro", sa.BigInteger(), nullable=False),
        sa.Column("latency_ms", sa.Integer(), nullable=False),
        sa.Column("fallback_used", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_llm_usage_ws_created", "llm_usage", ["workspace_id", "created_at"])
    op.create_index("ix_llm_usage_ep_created", "llm_usage", ["endpoint_id", "created_at"])
    op.create_index("ix_llm_usage_created", "llm_usage", ["created_at"])
    op.create_index("ix_llm_usage_user", "llm_usage", ["user_id"])
    op.create_index("ix_llm_usage_key", "llm_usage", ["api_key_id"])


def downgrade() -> None:
    op.drop_table("llm_usage")
    op.drop_table("llm_prices")
    op.drop_table("llm_endpoints")
    op.drop_table("llm_providers")
