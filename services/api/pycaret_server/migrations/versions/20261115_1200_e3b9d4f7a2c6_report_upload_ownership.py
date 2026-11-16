"""Report upload rows that name another workspace's file, or stray paths.

Revision ID: e3b9d4f7a2c6
Revises: c4e7a2d9b1f3
Create Date: 2026-11-15 12:00:00.000000+00:00

Read only: no schema change and no row is modified (follow-up sdc2).

New uploads are keyed ``data-sources/<workspace_id>/<uuid>.<ext>`` and the
readers refuse a row naming another workspace's upload. Existing objects
are not moved: this migration runs before object storage is guaranteed to
be up (the compose ``migrate`` service only waits for Postgres), and run
snapshots keep pointing at the old keys. Legacy ``data-sources/<uuid>.<ext>``
keys stay readable by the workspace whose upload row created them.

What this migration does is the one-off integrity check, so every install
logs it once on upgrade: upload objects named by rows of more than one
workspace, and rows of a kind that stores no file but carry a ``path``,
``stored_path`` or ``uri``. Only row and workspace ids are logged. The
same report is ``pycaret-server check-uploads``. Downgrade is a no-op.
"""

from __future__ import annotations

import logging

from alembic import op

revision = "e3b9d4f7a2c6"
down_revision = "c4e7a2d9b1f3"
branch_labels = None
depends_on = None

_log = logging.getLogger("alembic.runtime.migration.upload_ownership")


def upgrade() -> None:
    try:
        from pycaret_server.datasources.upload_integrity import (
            format_report,
            upload_integrity_report,
        )
    except Exception as exc:  # noqa: BLE001 — the report is advisory
        _log.warning("upload integrity report skipped: %s", exc)
        return
    report = upload_integrity_report(op.get_bind())
    lines = format_report(report)
    if not lines:
        _log.info("upload integrity: no shared uploads and no stray paths")
        return
    _log.warning(
        "upload integrity: %d finding(s); run `pycaret-server check-uploads` to list them again",
        len(lines),
    )
    for line in lines:
        _log.warning("upload integrity: %s", line)


def downgrade() -> None:
    # Nothing to undo: the upgrade only reads.
    pass
