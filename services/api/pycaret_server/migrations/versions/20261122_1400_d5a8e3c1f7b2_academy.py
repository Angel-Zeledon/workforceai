"""Academy: learner accounts, magic links, sessions, progress, exams, certificates.

Revision ID: d5a8e3c1f7b2
Revises: c8f4d2a6e9b1
Create Date: 2026-11-22 14:00:00.000000+00:00
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "d5a8e3c1f7b2"
down_revision = "c8f4d2a6e9b1"
branch_labels = None
depends_on = None


def _base() -> list[sa.Column]:
    return [
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    ]


def _learner_fk() -> sa.Column:
    return sa.Column(
        "learner_id",
        sa.String(length=36),
        sa.ForeignKey("academy_learners.id", ondelete="CASCADE"),
        nullable=False,
    )


def upgrade() -> None:
    op.create_table(
        "academy_learners",
        *_base(),
        sa.Column("email", sa.String(length=256), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("locale", sa.String(length=8), nullable=False),
        sa.Column("email_verified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_login_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_academy_learners_email", "academy_learners", ["email"], unique=True)

    op.create_table(
        "academy_login_tokens",
        *_base(),
        _learner_fk(),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("pending_name", sa.String(length=120), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index(
        "ix_academy_login_tokens_learner_id", "academy_login_tokens", ["learner_id"]
    )
    op.create_index(
        "ix_academy_login_tokens_token_hash", "academy_login_tokens", ["token_hash"], unique=True
    )

    op.create_table(
        "academy_sessions",
        *_base(),
        _learner_fk(),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_academy_sessions_learner_id", "academy_sessions", ["learner_id"])
    op.create_index(
        "ix_academy_sessions_token_hash", "academy_sessions", ["token_hash"], unique=True
    )

    op.create_table(
        "academy_progress",
        *_base(),
        _learner_fk(),
        sa.Column("course_id", sa.String(length=64), nullable=False),
        sa.Column("step", sa.String(length=160), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("learner_id", "course_id", "step", name="uq_academy_progress_step"),
    )
    op.create_index("ix_academy_progress_learner_id", "academy_progress", ["learner_id"])

    op.create_table(
        "academy_exam_attempts",
        *_base(),
        _learner_fk(),
        sa.Column("course_id", sa.String(length=64), nullable=False),
        sa.Column("course_version", sa.Integer(), nullable=False),
        sa.Column("locale", sa.String(length=8), nullable=False),
        sa.Column("plan", sa.JSON(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("submitted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("score", sa.Float(), nullable=True),
        sa.Column("passed", sa.Boolean(), nullable=True),
        sa.Column("result", sa.JSON(), nullable=True),
    )
    op.create_index(
        "ix_academy_attempts_learner_course",
        "academy_exam_attempts",
        ["learner_id", "course_id"],
    )

    op.create_table(
        "academy_certificates",
        *_base(),
        sa.Column("code", sa.String(length=24), nullable=False),
        _learner_fk(),
        sa.Column("course_id", sa.String(length=64), nullable=False),
        sa.Column("course_version", sa.Integer(), nullable=False),
        sa.Column("learner_name", sa.String(length=120), nullable=False),
        sa.Column("score", sa.Float(), nullable=False),
        sa.Column("issued_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("attempt_id", sa.String(length=36), nullable=True),
        sa.UniqueConstraint("learner_id", "course_id", name="uq_academy_certificate_course"),
    )
    op.create_index("ix_academy_certificates_code", "academy_certificates", ["code"], unique=True)
    op.create_index(
        "ix_academy_certificates_learner_id", "academy_certificates", ["learner_id"]
    )


def downgrade() -> None:
    op.drop_index("ix_academy_certificates_learner_id", table_name="academy_certificates")
    op.drop_index("ix_academy_certificates_code", table_name="academy_certificates")
    op.drop_table("academy_certificates")
    op.drop_index("ix_academy_attempts_learner_course", table_name="academy_exam_attempts")
    op.drop_table("academy_exam_attempts")
    op.drop_index("ix_academy_progress_learner_id", table_name="academy_progress")
    op.drop_table("academy_progress")
    op.drop_index("ix_academy_sessions_token_hash", table_name="academy_sessions")
    op.drop_index("ix_academy_sessions_learner_id", table_name="academy_sessions")
    op.drop_table("academy_sessions")
    op.drop_index("ix_academy_login_tokens_token_hash", table_name="academy_login_tokens")
    op.drop_index("ix_academy_login_tokens_learner_id", table_name="academy_login_tokens")
    op.drop_table("academy_login_tokens")
    op.drop_index("ix_academy_learners_email", table_name="academy_learners")
    op.drop_table("academy_learners")
