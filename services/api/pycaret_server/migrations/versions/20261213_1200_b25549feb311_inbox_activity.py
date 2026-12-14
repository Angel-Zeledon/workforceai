"""Inbox, activity feed, watches and chat / paging routes (inbox-activity).

Adds ``activity_events``, ``inbox_items``, ``activity_watches``, ``inbox_preferences`` and
``inbox_routes``. Reversible.

Revision ID: b25549feb311
Revises: b3d5f7a9c1e2
Create Date: 2026-12-13 12:00:00.000000+00:00
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "b25549feb311"
down_revision = "b3d5f7a9c1e2"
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
        "workspace_id",
        sa.String(length=36),
        sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )


def _user(name: str, *, nullable: bool = True, ondelete: str = "SET NULL") -> sa.Column:
    return sa.Column(name, sa.String(length=36), sa.ForeignKey("users.id", ondelete=ondelete), nullable=nullable)


def upgrade() -> None:
    op.create_table(
        "activity_events",
        *_base(),
        _ws(),
        sa.Column("project_id", sa.String(length=36), index=True),
        _user("actor_id"),
        sa.Column("actor_label", sa.String(length=160)),
        sa.Column("verb", sa.String(length=64), nullable=False, index=True),
        sa.Column("category", sa.String(length=16), nullable=False, server_default="watch"),
        sa.Column("severity", sa.String(length=8), nullable=False, server_default="info"),
        sa.Column("entity_kind", sa.String(length=48)),
        sa.Column("entity_id", sa.String(length=64)),
        sa.Column("entity_name", sa.String(length=200)),
        sa.Column("summary", sa.String(length=300)),
        sa.Column("link", sa.String(length=300)),
        sa.Column("payload", sa.JSON()),
    )
    op.create_index("ix_activity_ws_created", "activity_events", ["workspace_id", "created_at"])
    op.create_index("ix_activity_entity", "activity_events", ["entity_kind", "entity_id", "created_at"])

    op.create_table(
        "inbox_items",
        *_base(),
        _user("user_id", nullable=False, ondelete="CASCADE"),
        _ws(),
        sa.Column(
            "event_id",
            sa.String(length=36),
            sa.ForeignKey("activity_events.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("category", sa.String(length=16), nullable=False),
        sa.Column("reason", sa.String(length=16), nullable=False, server_default="watch"),
        sa.Column("in_app", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("email_pending", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("read_at", sa.DateTime(timezone=True)),
        sa.Column("emailed_at", sa.DateTime(timezone=True)),
        sa.UniqueConstraint("user_id", "event_id", name="uq_inbox_user_event"),
    )
    op.create_index("ix_inbox_items_user_id", "inbox_items", ["user_id"])
    op.create_index("ix_inbox_user_read", "inbox_items", ["user_id", "read_at", "created_at"])

    op.create_table(
        "activity_watches",
        *_base(),
        _user("user_id", nullable=False, ondelete="CASCADE"),
        _ws(),
        sa.Column("entity_kind", sa.String(length=48), nullable=False),
        sa.Column("entity_id", sa.String(length=64), nullable=False, index=True),
        sa.Column("entity_name", sa.String(length=200)),
        sa.Column("level", sa.String(length=10), nullable=False, server_default="all"),
        sa.UniqueConstraint("user_id", "entity_kind", "entity_id", name="uq_activity_watch"),
    )
    op.create_index("ix_activity_watches_user_id", "activity_watches", ["user_id"])

    op.create_table(
        "inbox_preferences",
        *_base(),
        sa.Column(
            "user_id",
            sa.String(length=36),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
            unique=True,
            index=True,
        ),
        sa.Column("channels", sa.JSON()),
        sa.Column("digest", sa.String(length=8), nullable=False, server_default="off"),
        sa.Column("last_digest_at", sa.DateTime(timezone=True)),
    )

    op.create_table(
        "inbox_routes",
        *_base(),
        _ws(),
        sa.Column(
            "destination_id",
            sa.String(length=36),
            sa.ForeignKey("action_destinations.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("categories", sa.JSON()),
        sa.Column("min_severity", sa.String(length=8), nullable=False, server_default="warning"),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        _user("created_by"),
        sa.Column("sent_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_sent_at", sa.DateTime(timezone=True)),
        sa.Column("last_status", sa.String(length=16)),
        sa.Column("last_error", sa.String(length=300)),
    )


def downgrade() -> None:
    op.drop_table("inbox_routes")
    op.drop_table("inbox_preferences")
    op.drop_index("ix_activity_watches_user_id", table_name="activity_watches")
    op.drop_table("activity_watches")
    op.drop_index("ix_inbox_user_read", table_name="inbox_items")
    op.drop_index("ix_inbox_items_user_id", table_name="inbox_items")
    op.drop_table("inbox_items")
    op.drop_index("ix_activity_entity", table_name="activity_events")
    op.drop_index("ix_activity_ws_created", table_name="activity_events")
    op.drop_table("activity_events")
