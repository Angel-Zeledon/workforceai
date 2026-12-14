"""Experiment tracking at parity: nested runs, notes, search, inputs, logged models, reports, imports.

Adds ``tracking_runs.parent_run_id / notes / deleted_at``, ``tracking_experiments``,
``tracking_metric_latest`` (back-filled from ``tracking_metrics``), ``tracking_inputs``,
``tracking_logged_models``, ``tracking_model_files``, registry key/value tags, aliases and the
``deployable`` / ``source`` / ``logged_model_id`` columns of a version, ``tracking_reports``,
``tracking_report_versions`` and ``tracking_imports``. Reversible: downgrade drops exactly these.

Revision ID: c4e8a2f6d1b3
Revises: d7e1a3c5b9f2
Create Date: 2026-12-09 10:00:00.000000+00:00
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "c4e8a2f6d1b3"
down_revision = "d7e1a3c5b9f2"
branch_labels = None
depends_on = None

_BigId = sa.BigInteger().with_variant(sa.Integer(), "sqlite")


def _ts() -> list[sa.Column]:
    return [
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    ]


def upgrade() -> None:
    with op.batch_alter_table("tracking_runs") as batch:
        batch.add_column(sa.Column("parent_run_id", sa.String(length=36), nullable=True))
        batch.add_column(sa.Column("notes", sa.Text(), nullable=True))
        batch.add_column(sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True))
        batch.create_foreign_key(
            "fk_tracking_runs_parent_run_id", "runs", ["parent_run_id"], ["id"], ondelete="SET NULL"
        )
        batch.create_index("ix_tracking_runs_parent_run_id", ["parent_run_id"])

    op.create_table(
        "tracking_experiments",
        sa.Column(
            "experiment_id",
            sa.String(length=36),
            sa.ForeignKey("experiments.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "workspace_id",
            sa.String(length=36),
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("tags", sa.JSON(), nullable=True),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_tracking_experiments_workspace_id", "tracking_experiments", ["workspace_id"])

    op.create_table(
        "tracking_metric_latest",
        sa.Column(
            "run_id",
            sa.String(length=36),
            sa.ForeignKey("runs.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("key", sa.String(length=250), primary_key=True),
        sa.Column("value", sa.Float(), nullable=False),
        sa.Column("step", sa.BigInteger(), nullable=False),
        sa.Column("ts_ms", sa.BigInteger(), nullable=False),
        sa.Column("point_id", _BigId, nullable=False),
    )
    op.create_index(
        "ix_tracking_metric_latest_key_value", "tracking_metric_latest", ["key", "value"]
    )
    # Back-fill: for every (run, key) the point with the highest step, ties -> the later row.
    op.execute(
        """
        INSERT INTO tracking_metric_latest (run_id, key, value, step, ts_ms, point_id)
        SELECT m.run_id, m.key, m.value, m.step, m.ts_ms, m.id
        FROM tracking_metrics m
        WHERE m.id = (
            SELECT m2.id FROM tracking_metrics m2
            WHERE m2.run_id = m.run_id AND m2.key = m.key
            ORDER BY m2.step DESC, m2.id DESC
            LIMIT 1
        )
        """
    )

    op.create_table(
        "tracking_inputs",
        sa.Column("id", _BigId, primary_key=True, autoincrement=True),
        sa.Column(
            "run_id",
            sa.String(length=36),
            sa.ForeignKey("runs.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "dataset_id",
            sa.String(length=36),
            sa.ForeignKey("datasets.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("name", sa.String(length=256), nullable=False),
        sa.Column("digest", sa.String(length=64), nullable=False),
        sa.Column("source_type", sa.String(length=32), nullable=True),
        sa.Column("source", sa.Text(), nullable=True),
        sa.Column("schema_json", sa.JSON(), nullable=True),
        sa.Column("profile", sa.JSON(), nullable=True),
        sa.Column("context", sa.String(length=64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("run_id", "name", "digest", "context", name="uq_tracking_input"),
    )
    op.create_index("ix_tracking_inputs_run_id", "tracking_inputs", ["run_id"])
    op.create_index("ix_tracking_inputs_dataset_id", "tracking_inputs", ["dataset_id"])

    op.create_table(
        "tracking_logged_models",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column(
            "workspace_id",
            sa.String(length=36),
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "experiment_id",
            sa.String(length=36),
            sa.ForeignKey("experiments.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "run_id",
            sa.String(length=36),
            sa.ForeignKey("runs.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("name", sa.String(length=256), nullable=False),
        sa.Column("flavor", sa.String(length=64), nullable=True),
        sa.Column("model_type", sa.String(length=64), nullable=True),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("signature", sa.JSON(), nullable=True),
        sa.Column("input_example", sa.JSON(), nullable=True),
        sa.Column("params", sa.JSON(), nullable=True),
        sa.Column("tags", sa.JSON(), nullable=True),
        sa.Column("metrics", sa.JSON(), nullable=True),
        sa.Column("file_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("file_bytes", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column(
            "created_by",
            sa.String(length=36),
            sa.ForeignKey("users.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        *_ts(),
    )
    for col in ("workspace_id", "experiment_id", "run_id"):
        op.create_index(f"ix_tracking_logged_models_{col}", "tracking_logged_models", [col])

    op.create_table(
        "tracking_model_files",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column(
            "model_id",
            sa.String(length=36),
            sa.ForeignKey("tracking_logged_models.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("name", sa.String(length=512), nullable=False),
        sa.Column("uri", sa.String(length=1024), nullable=False),
        sa.Column("size_bytes", sa.BigInteger(), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=True),
        sa.Column("content_type", sa.String(length=128), nullable=True),
        *_ts(),
        sa.UniqueConstraint("model_id", "name", name="uq_tracking_model_file"),
    )
    op.create_index("ix_tracking_model_files_model_id", "tracking_model_files", ["model_id"])

    with op.batch_alter_table("registered_models") as batch:
        batch.add_column(sa.Column("kv_tags", sa.JSON(), nullable=True))
    with op.batch_alter_table("registered_model_versions") as batch:
        batch.add_column(
            sa.Column("deployable", sa.Boolean(), nullable=False, server_default=sa.true())
        )
        batch.add_column(sa.Column("source", sa.String(length=1024), nullable=True))
        batch.add_column(sa.Column("logged_model_id", sa.String(length=36), nullable=True))
        batch.add_column(sa.Column("kv_tags", sa.JSON(), nullable=True))
        batch.create_foreign_key(
            "fk_registered_model_versions_logged_model_id",
            "tracking_logged_models",
            ["logged_model_id"],
            ["id"],
            ondelete="SET NULL",
        )
        batch.create_index("ix_registered_model_versions_logged_model_id", ["logged_model_id"])

    op.create_table(
        "registered_model_aliases",
        sa.Column(
            "registered_model_id",
            sa.String(length=36),
            sa.ForeignKey("registered_models.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("alias", sa.String(length=256), primary_key=True),
        sa.Column(
            "version_id",
            sa.String(length=36),
            sa.ForeignKey("registered_model_versions.id", ondelete="CASCADE"),
            nullable=False,
        ),
    )
    op.create_index(
        "ix_registered_model_aliases_version_id", "registered_model_aliases", ["version_id"]
    )

    op.create_table(
        "tracking_reports",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column(
            "workspace_id",
            sa.String(length=36),
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "project_id",
            sa.String(length=36),
            sa.ForeignKey("projects.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("current_version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column(
            "created_by",
            sa.String(length=36),
            sa.ForeignKey("users.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "updated_by",
            sa.String(length=36),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        *_ts(),
    )
    op.create_index("ix_tracking_reports_workspace_id", "tracking_reports", ["workspace_id"])
    op.create_index("ix_tracking_reports_project_id", "tracking_reports", ["project_id"])

    op.create_table(
        "tracking_report_versions",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column(
            "report_id",
            sa.String(length=36),
            sa.ForeignKey("tracking_reports.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("content", sa.JSON(), nullable=False),
        sa.Column("note", sa.String(length=280), nullable=True),
        sa.Column(
            "created_by",
            sa.String(length=36),
            sa.ForeignKey("users.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("report_id", "version", name="uq_tracking_report_version"),
    )
    op.create_index(
        "ix_tracking_report_versions_report_id", "tracking_report_versions", ["report_id"]
    )

    op.create_table(
        "tracking_imports",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column(
            "workspace_id",
            sa.String(length=36),
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "project_id",
            sa.String(length=36),
            sa.ForeignKey("projects.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("source", sa.String(length=1024), nullable=True),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("options", sa.JSON(), nullable=True),
        sa.Column("counts", sa.JSON(), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column(
            "created_by",
            sa.String(length=36),
            sa.ForeignKey("users.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        *_ts(),
    )
    op.create_index("ix_tracking_imports_workspace_id", "tracking_imports", ["workspace_id"])
    op.create_index("ix_tracking_imports_project_id", "tracking_imports", ["project_id"])
    op.create_index("ix_tracking_imports_status", "tracking_imports", ["status"])


def downgrade() -> None:
    op.drop_table("tracking_imports")
    op.drop_table("tracking_report_versions")
    op.drop_table("tracking_reports")
    op.drop_table("registered_model_aliases")
    with op.batch_alter_table("registered_model_versions") as batch:
        batch.drop_index("ix_registered_model_versions_logged_model_id")
        batch.drop_constraint("fk_registered_model_versions_logged_model_id", type_="foreignkey")
        batch.drop_column("kv_tags")
        batch.drop_column("logged_model_id")
        batch.drop_column("source")
        batch.drop_column("deployable")
    with op.batch_alter_table("registered_models") as batch:
        batch.drop_column("kv_tags")
    op.drop_table("tracking_model_files")
    op.drop_table("tracking_logged_models")
    op.drop_table("tracking_inputs")
    op.drop_table("tracking_metric_latest")
    op.drop_table("tracking_experiments")
    with op.batch_alter_table("tracking_runs") as batch:
        batch.drop_index("ix_tracking_runs_parent_run_id")
        batch.drop_constraint("fk_tracking_runs_parent_run_id", type_="foreignkey")
        batch.drop_column("deleted_at")
        batch.drop_column("notes")
        batch.drop_column("parent_run_id")
