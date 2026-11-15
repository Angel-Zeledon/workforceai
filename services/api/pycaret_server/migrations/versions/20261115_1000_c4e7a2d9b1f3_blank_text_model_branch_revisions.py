"""Blank default-branch revisions on sentence_embeddings steps.

Revision ID: c4e7a2d9b1f3
Revises: 492abec9d229
Create Date: 2026-11-15 10:00:00.000000+00:00

Data only. Security fix FL-1 accepts a ``sentence_embeddings`` ``revision``
only when it is empty (the allowlist's pinned commit for the model) or a
full commit sha. Saved steps whose revision is ``""``, ``main`` or
``master`` meant "the default branch", so they become empty and keep
compiling, now deterministically. Any other branch or tag name is left as
is: validation rejects it and asks the user for a commit sha.

Rewritten: ``pipeline_specs.steps_json``, ``pipeline_templates.steps_json``,
and the step copies carried by runs and jobs that have not started yet
(``runs.snapshot`` / ``jobs.payload`` key ``pipeline_spec_steps``).
Downgrade is a no-op: the original branch names are not kept.
"""

from __future__ import annotations

from typing import Any

from alembic import op
import sqlalchemy as sa


revision = "c4e7a2d9b1f3"
down_revision = "492abec9d229"
branch_labels = None
depends_on = None

#: Step type ids of the sentence-transformer step (no aliases exist).
_STEP_TYPES = {"sentence_embeddings"}
_DEFAULT_BRANCHES = {"", "main", "master"}
_NOT_STARTED = ("queued", "pending")


def blank_default_branch_revisions(steps: Any) -> tuple[Any, bool]:
    """Return ``(steps, changed)`` with default-branch revisions set to ``None``."""
    if not isinstance(steps, list):
        return steps, False
    changed = False
    out = []
    for step in steps:
        if (
            isinstance(step, dict)
            and step.get("type") in _STEP_TYPES
            and isinstance(step.get("params"), dict)
            and isinstance(step["params"].get("revision"), str)
            and step["params"]["revision"].strip().lower() in _DEFAULT_BRANCHES
        ):
            step = {**step, "params": {**step["params"], "revision": None}}
            changed = True
        out.append(step)
    return out, changed


def _rewrite_steps_column(table: sa.Table, column: str) -> None:
    bind = op.get_bind()
    col = table.c[column]
    for row_id, steps in bind.execute(sa.select(table.c.id, col)).all():
        new, changed = blank_default_branch_revisions(steps)
        if changed:
            bind.execute(table.update().where(table.c.id == row_id).values({column: new}))


def _rewrite_nested(table: sa.Table, column: str) -> None:
    bind = op.get_bind()
    col = table.c[column]
    rows = bind.execute(sa.select(table.c.id, col).where(table.c.status.in_(_NOT_STARTED))).all()
    for row_id, doc in rows:
        if not isinstance(doc, dict) or "pipeline_spec_steps" not in doc:
            continue
        new, changed = blank_default_branch_revisions(doc["pipeline_spec_steps"])
        if changed:
            bind.execute(
                table.update()
                .where(table.c.id == row_id)
                .values({column: {**doc, "pipeline_spec_steps": new}})
            )


def upgrade() -> None:
    for name in ("pipeline_specs", "pipeline_templates"):
        t = sa.table(name, sa.column("id", sa.String), sa.column("steps_json", sa.JSON))
        _rewrite_steps_column(t, "steps_json")
    runs = sa.table(
        "runs",
        sa.column("id", sa.String),
        sa.column("status", sa.String),
        sa.column("snapshot", sa.JSON),
    )
    _rewrite_nested(runs, "snapshot")
    jobs = sa.table(
        "jobs",
        sa.column("id", sa.String),
        sa.column("status", sa.String),
        sa.column("payload", sa.JSON),
    )
    _rewrite_nested(jobs, "payload")


def downgrade() -> None:
    # Nothing to undo: the blanked branch names meant the default branch.
    pass
