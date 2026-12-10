"""Code-first training: environments, code bundles, training jobs + logs, model packages.

Adds ``training_environments``, ``training_code_bundles``, ``training_jobs``,
``training_job_logs``, ``model_packages`` and ``package_requests``. Reversible:
downgrade drops exactly these tables.

Revision ID: d7e1a3c5b9f2
Revises: f1a3c5e7b9d2
Create Date: 2026-12-09 11:00:00.000000+00:00
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "d7e1a3c5b9f2"
down_revision = "f1a3c5e7b9d2"
branch_labels = None
depends_on = None

_BigId = sa.BigInteger().with_variant(sa.Integer(), "sqlite")


def _ts() -> list[sa.Column]:
    return [
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    ]


def _fk(name: str, target: str, ondelete: str, nullable: bool = True) -> sa.Column:
    return sa.Column(name, sa.String(length=36), sa.ForeignKey(target, ondelete=ondelete), nullable=nullable)


def upgrade() -> None:
    op.create_table(
        "training_environments",
        sa.Column("id", sa.String(length=36), primary_key=True),
        _fk("workspace_id", "workspaces.id", "CASCADE", nullable=False),
        sa.Column("name", sa.String(length=128), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("python_version", sa.String(length=16), nullable=True),
        sa.Column("spec", sa.Text(), nullable=False),
        sa.Column("spec_hash", sa.String(length=64), nullable=False),
        sa.Column("gpu", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
        _fk("created_by", "users.id", "SET NULL"),
        *_ts(),
        sa.UniqueConstraint("workspace_id", "name", "version", name="uq_training_env_version"),
    )
    op.create_index("ix_training_environments_workspace_id", "training_environments", ["workspace_id"])
    op.create_index("ix_training_environments_spec_hash", "training_environments", ["spec_hash"])
    op.create_index("ix_training_environments_created_by", "training_environments", ["created_by"])

    op.create_table(
        "training_code_bundles",
        sa.Column("id", sa.String(length=36), primary_key=True),
        _fk("workspace_id", "workspaces.id", "CASCADE", nullable=False),
        sa.Column("filename", sa.String(length=256), nullable=False),
        sa.Column("archive", sa.String(length=8), nullable=False),
        sa.Column("stored_path", sa.String(length=1024), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("size_bytes", sa.BigInteger(), nullable=False),
        sa.Column("file_count", sa.Integer(), nullable=False),
        _fk("created_by", "users.id", "SET NULL"),
        *_ts(),
    )
    op.create_index("ix_training_code_bundles_workspace_id", "training_code_bundles", ["workspace_id"])
    op.create_index("ix_training_code_bundles_created_by", "training_code_bundles", ["created_by"])

    op.create_table(
        "training_jobs",
        sa.Column("id", sa.String(length=36), primary_key=True),
        _fk("workspace_id", "workspaces.id", "CASCADE", nullable=False),
        _fk("project_id", "projects.id", "SET NULL"),
        sa.Column("name", sa.String(length=128), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("spec", sa.JSON(), nullable=False),
        _fk("environment_id", "training_environments.id", "SET NULL"),
        sa.Column("nodes", sa.Integer(), nullable=False),
        sa.Column("gpu_count", sa.Integer(), nullable=False),
        sa.Column("max_retries", sa.Integer(), nullable=False),
        sa.Column("attempt", sa.Integer(), nullable=False),
        sa.Column("timeout_seconds", sa.Integer(), nullable=False),
        _fk("tracking_run_id", "runs.id", "SET NULL"),
        _fk("api_key_id", "api_keys.id", "SET NULL"),
        sa.Column("package_id", sa.String(length=36), nullable=True),
        sa.Column("gpu_seconds", sa.Float(), nullable=False, server_default="0"),
        sa.Column("error_code", sa.String(length=64), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("retry_of", sa.String(length=36), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        _fk("created_by", "users.id", "SET NULL"),
        *_ts(),
    )
    for col in ("workspace_id", "project_id", "status", "environment_id", "tracking_run_id",
                "api_key_id", "package_id", "retry_of", "created_by"):
        op.create_index(f"ix_training_jobs_{col}", "training_jobs", [col])

    op.create_table(
        "training_job_logs",
        sa.Column("id", _BigId, primary_key=True, autoincrement=True),
        _fk("training_job_id", "training_jobs.id", "CASCADE", nullable=False),
        sa.Column("node", sa.Integer(), nullable=False),
        sa.Column("attempt", sa.Integer(), nullable=False),
        sa.Column("stream", sa.String(length=8), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_training_job_logs_training_job_id", "training_job_logs", ["training_job_id"])
    op.create_index("ix_training_job_logs_job_id_id", "training_job_logs", ["training_job_id", "id"])

    op.create_table(
        "model_packages",
        sa.Column("id", sa.String(length=36), primary_key=True),
        _fk("workspace_id", "workspaces.id", "CASCADE", nullable=False),
        sa.Column("name", sa.String(length=128), nullable=False),
        sa.Column("flavor", sa.String(length=32), nullable=False),
        sa.Column("framework", sa.String(length=64), nullable=True),
        sa.Column("framework_version", sa.String(length=32), nullable=True),
        sa.Column("manifest", sa.JSON(), nullable=False),
        sa.Column("stored_path", sa.String(length=1024), nullable=False),
        sa.Column("archive", sa.String(length=8), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("size_bytes", sa.BigInteger(), nullable=False),
        sa.Column("gpu", sa.Boolean(), nullable=False, server_default=sa.false()),
        _fk("environment_id", "training_environments.id", "SET NULL"),
        sa.Column("origin", sa.String(length=16), nullable=False),
        sa.Column("training_job_id", sa.String(length=36), nullable=True),
        _fk("registered_model_version_id", "registered_model_versions.id", "SET NULL"),
        _fk("server_model_id", "pipelines.id", "SET NULL"),
        sa.Column("server_model_bytes", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("serving_status", sa.String(length=16), nullable=False, server_default="off"),
        sa.Column("serving_job_id", sa.String(length=36), nullable=True),
        _fk("serving_agent_id", "compute_agents.id", "SET NULL"),
        sa.Column("serving_gpu", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("serving_error", sa.String(length=300), nullable=True),
        _fk("created_by", "users.id", "SET NULL"),
        *_ts(),
    )
    for col in ("workspace_id", "flavor", "environment_id", "training_job_id",
                "registered_model_version_id", "server_model_id", "serving_job_id",
                "serving_agent_id", "created_by"):
        op.create_index(f"ix_model_packages_{col}", "model_packages", [col])

    op.create_table(
        "package_requests",
        sa.Column("id", sa.String(length=36), primary_key=True),
        _fk("package_id", "model_packages.id", "CASCADE", nullable=False),
        sa.Column("job_id", sa.String(length=36), nullable=False),
        sa.Column("status", sa.String(length=12), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=True),
        sa.Column("response", sa.JSON(), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        *_ts(),
    )
    for col in ("package_id", "job_id", "status"):
        op.create_index(f"ix_package_requests_{col}", "package_requests", [col])


def downgrade() -> None:
    for col in ("package_id", "job_id", "status"):
        op.drop_index(f"ix_package_requests_{col}", table_name="package_requests")
    op.drop_table("package_requests")
    for col in ("workspace_id", "flavor", "environment_id", "training_job_id",
                "registered_model_version_id", "server_model_id", "serving_job_id",
                "serving_agent_id", "created_by"):
        op.drop_index(f"ix_model_packages_{col}", table_name="model_packages")
    op.drop_table("model_packages")
    op.drop_index("ix_training_job_logs_job_id_id", table_name="training_job_logs")
    op.drop_index("ix_training_job_logs_training_job_id", table_name="training_job_logs")
    op.drop_table("training_job_logs")
    for col in ("workspace_id", "project_id", "status", "environment_id", "tracking_run_id",
                "api_key_id", "package_id", "retry_of", "created_by"):
        op.drop_index(f"ix_training_jobs_{col}", table_name="training_jobs")
    op.drop_table("training_jobs")
    op.drop_index("ix_training_code_bundles_created_by", table_name="training_code_bundles")
    op.drop_index("ix_training_code_bundles_workspace_id", table_name="training_code_bundles")
    op.drop_table("training_code_bundles")
    op.drop_index("ix_training_environments_created_by", table_name="training_environments")
    op.drop_index("ix_training_environments_spec_hash", table_name="training_environments")
    op.drop_index("ix_training_environments_workspace_id", table_name="training_environments")
    op.drop_table("training_environments")
