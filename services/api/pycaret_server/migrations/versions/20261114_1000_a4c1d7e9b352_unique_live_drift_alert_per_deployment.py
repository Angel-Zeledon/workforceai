"""Unique live drift alert per deployment.

Revision ID: a4c1d7e9b352
Revises: 492abec9d229
Create Date: 2026-11-14 10:00:00.000000+00:00

Two concurrent drift checks could both open an alert for one deployment and
both notify. A partial unique index now allows at most one live (open or
acknowledged) alert per deployment. Defensive: any duplicate live alerts that
already exist are resolved first (the newest stays), otherwise the index
could not be created. Works on SQLite and Postgres.
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "a4c1d7e9b352"
down_revision = "492abec9d229"
branch_labels = None
depends_on = None

_INDEX = "uq_drift_alerts_one_live_per_deployment"
_LIVE = "status IN ('open', 'acknowledged')"


def upgrade() -> None:
    bind = op.get_bind()
    rows = bind.execute(
        sa.text(
            "SELECT id, deployment_id FROM drift_alerts "
            f"WHERE {_LIVE} ORDER BY deployment_id, created_at DESC, id DESC"
        )
    ).all()
    seen: set[str] = set()
    extras: list[str] = []
    for alert_id, deployment_id in rows:
        if deployment_id in seen:
            extras.append(alert_id)
        else:
            seen.add(deployment_id)
    for alert_id in extras:
        bind.execute(
            sa.text(
                "UPDATE drift_alerts SET status = 'resolved', "
                "resolved_at = CURRENT_TIMESTAMP WHERE id = :id"
            ),
            {"id": alert_id},
        )
    op.create_index(
        _INDEX,
        "drift_alerts",
        ["deployment_id"],
        unique=True,
        sqlite_where=sa.text(_LIVE),
        postgresql_where=sa.text(_LIVE),
    )


def downgrade() -> None:
    op.drop_index(_INDEX, table_name="drift_alerts")
