"""Data-science requests, their conversation, and materialised-dataset recipes.

Revision ID: e56a92c1cb12
Revises: b3d5f7a9c1e2, c4e6a8b0d2f5, c4e8a2d6f0b7, e7b3d9f1a5c8
Create Date: 2026-12-13 15:00:00.000000+00:00

The four parents are the heads of the branches merged before this package (scheduler lease epoch,
saved pivots, row security, saved queries): this revision also merges them.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "e56a92c1cb12"
down_revision = ("b3d5f7a9c1e2", "c4e6a8b0d2f5", "c4e8a2d6f0b7", "e7b3d9f1a5c8")
branch_labels = None
depends_on = None


def _ts() -> list[sa.Column]:
    return [
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    ]


def upgrade() -> None:
    op.create_table(
        "data_requests",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("workspace_id", sa.String(36), sa.ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False),
        sa.Column("number", sa.Integer(), nullable=False),
        sa.Column("title", sa.String(160), nullable=False),
        sa.Column("question", sa.Text(), nullable=False),
        sa.Column("target_metric", sa.String(200)),
        sa.Column("priority", sa.String(8), nullable=False),
        sa.Column("due_date", sa.Date()),
        sa.Column("status", sa.String(12), nullable=False),
        sa.Column("requester_id", sa.String(36), sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("assignee_id", sa.String(36), sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("context_kind", sa.String(12), nullable=False),
        sa.Column("context_id", sa.String(64)),
        sa.Column("context_name", sa.String(200)),
        sa.Column("context_json", sa.JSON()),
        sa.Column("project_id", sa.String(36)),
        sa.Column("data_source_id", sa.String(36)),
        sa.Column("materialization_id", sa.String(36)),
        sa.Column("brief", sa.Text()),
        sa.Column("brief_by", sa.String(10)),
        sa.Column("deliverables", sa.JSON(), nullable=False),
        sa.Column("decline_reason", sa.String(500)),
        sa.Column("accepted_at", sa.DateTime(timezone=True)),
        sa.Column("delivered_at", sa.DateTime(timezone=True)),
        sa.Column("closed_at", sa.DateTime(timezone=True)),
        *_ts(),
        sa.UniqueConstraint("workspace_id", "number", name="uq_data_request_number"),
    )
    op.create_index("ix_data_requests_workspace_id", "data_requests", ["workspace_id"])
    op.create_index("ix_data_requests_status", "data_requests", ["status"])
    op.create_index("ix_data_requests_requester_id", "data_requests", ["requester_id"])
    op.create_index("ix_data_requests_assignee_id", "data_requests", ["assignee_id"])
    op.create_index("ix_data_requests_project_id", "data_requests", ["project_id"])
    op.create_index("ix_data_requests_ws_status", "data_requests", ["workspace_id", "status"])

    op.create_table(
        "data_request_events",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("request_id", sa.String(36), sa.ForeignKey("data_requests.id", ondelete="CASCADE"), nullable=False),
        sa.Column("workspace_id", sa.String(36), sa.ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False),
        sa.Column("actor_id", sa.String(36), sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("kind", sa.String(12), nullable=False),
        sa.Column("body", sa.Text()),
        sa.Column("meta", sa.JSON()),
        *_ts(),
    )
    op.create_index("ix_data_request_events_request_id", "data_request_events", ["request_id"])
    op.create_index("ix_data_request_events_workspace_id", "data_request_events", ["workspace_id"])

    op.create_table(
        "materializations",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("workspace_id", sa.String(36), sa.ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("source_kind", sa.String(8), nullable=False),
        sa.Column("source_id", sa.String(36), nullable=False),
        sa.Column("params", sa.JSON()),
        sa.Column("row_limit", sa.Integer()),
        sa.Column("data_source_id", sa.String(36)),
        sa.Column("frequency", sa.String(8), nullable=False),
        sa.Column("schedule_job_id", sa.String(36)),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("owner_id", sa.String(36), sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("request_id", sa.String(36)),
        sa.Column("last_run_at", sa.DateTime(timezone=True)),
        sa.Column("last_status", sa.String(10)),
        sa.Column("last_error", sa.String(500)),
        sa.Column("last_error_code", sa.String(60)),
        sa.Column("last_version", sa.Integer()),
        sa.Column("last_rows", sa.Integer()),
        sa.Column("run_count", sa.Integer(), nullable=False),
        *_ts(),
        sa.UniqueConstraint("workspace_id", "name", name="uq_materialization_name"),
    )
    op.create_index("ix_materializations_workspace_id", "materializations", ["workspace_id"])
    op.create_index("ix_materializations_source_id", "materializations", ["source_id"])
    op.create_index("ix_materializations_data_source_id", "materializations", ["data_source_id"])
    op.create_index("ix_materializations_owner_id", "materializations", ["owner_id"])
    op.create_index("ix_materializations_request_id", "materializations", ["request_id"])


def downgrade() -> None:
    for name in ("request_id", "owner_id", "data_source_id", "source_id", "workspace_id"):
        op.drop_index(f"ix_materializations_{name}", table_name="materializations")
    op.drop_table("materializations")
    op.drop_index("ix_data_request_events_workspace_id", table_name="data_request_events")
    op.drop_index("ix_data_request_events_request_id", table_name="data_request_events")
    op.drop_table("data_request_events")
    for name in ("ix_data_requests_ws_status", "ix_data_requests_project_id", "ix_data_requests_assignee_id",
                 "ix_data_requests_requester_id", "ix_data_requests_status", "ix_data_requests_workspace_id"):
        op.drop_index(name, table_name="data_requests")
    op.drop_table("data_requests")
