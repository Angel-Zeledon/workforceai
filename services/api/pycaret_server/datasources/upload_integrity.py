"""One-off integrity check of stored upload locations (follow-up sdc2).

Before the location checks (audit DC-1) a DataSource ``config`` was stored
as the caller sent it, so a row may still name another workspace's upload
or carry a ``path`` on a kind that never stores a file. The readers refuse
both now; this report finds the rows so an operator can delete them.

Run it with ``pycaret-server check-uploads``. The Alembic migration
``e3b9d4f7a2c6`` runs it once on upgrade and logs the result. It only
reads, and it names rows, never the locations they hold.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from typing import Any

import sqlalchemy as sa

from pycaret_server.datasources.uploads import UPLOAD_KINDS, locate_upload, upload_uri

#: Config keys an upload reader would follow.
LOCATION_KEYS = ("path", "stored_path", "uri")

_DATA_SOURCES = sa.table(
    "data_sources",
    sa.column("id", sa.String),
    sa.column("workspace_id", sa.String),
    sa.column("kind", sa.String),
    sa.column("config", sa.JSON),
    sa.column("created_at", sa.DateTime(timezone=True)),
)


def build_report(rows: Iterable[tuple[str, str, str, Any, Any]]) -> dict[str, list[dict]]:
    """Report over ``(id, workspace_id, kind, config, created_at)`` rows.

    Returns
    -------
    dict
        ``shared_uploads``: one entry per stored upload object named by
        rows of more than one workspace, with the rows, the workspaces and
        the owner (workspace of the earliest row, the one its upload route
        created; ``None`` on a tie). ``non_upload_paths``: rows of a kind
        that stores no file but whose config carries a location key.
    """
    by_object: dict[tuple[str | None, str], list[tuple[Any, str, str]]] = defaultdict(list)
    stray: list[dict] = []
    for ds_id, ws_id, kind, cfg, created_at in rows:
        cfg = cfg if isinstance(cfg, dict) else {}
        if kind not in UPLOAD_KINDS:
            keys = [k for k in LOCATION_KEYS if cfg.get(k)]
            if keys:
                stray.append(
                    {"data_source_id": ds_id, "workspace_id": ws_id, "kind": kind, "keys": keys}
                )
            continue
        loc = locate_upload(upload_uri(cfg))
        if loc is None or loc.kind == "sample":
            continue
        by_object[loc.identity].append((created_at, ws_id, ds_id))

    shared: list[dict] = []
    for (key_ws, name), entries in sorted(by_object.items(), key=lambda kv: kv[0][1]):
        workspaces = {ws for _t, ws, _id in entries}
        if len(workspaces) < 2:
            continue
        entries.sort(key=lambda e: (e[0] is None, e[0]))
        earliest = entries[0][0]
        firsts = {ws for t, ws, _id in entries if t == earliest}
        shared.append(
            {
                "object": name if key_ws is None else f"{key_ws}/{name}",
                "workspace_ids": sorted(workspaces),
                "data_source_ids": sorted(i for _t, _ws, i in entries),
                "owner_workspace_id": key_ws
                if key_ws is not None
                else (firsts.pop() if len(firsts) == 1 else None),
            }
        )
    stray.sort(key=lambda r: r["data_source_id"])
    return {"shared_uploads": shared, "non_upload_paths": stray}


def upload_integrity_report(bind: Any) -> dict[str, list[dict]]:
    """Run :func:`build_report` against ``bind`` (an ORM session or a connection)."""
    t = _DATA_SOURCES
    rows = bind.execute(sa.select(t.c.id, t.c.workspace_id, t.c.kind, t.c.config, t.c.created_at))
    return build_report(tuple(r) for r in rows)


def format_report(report: dict[str, list[dict]]) -> list[str]:
    """Human-readable lines, one per finding. Empty when the data is clean."""
    lines: list[str] = []
    for s in report["shared_uploads"]:
        lines.append(
            f"shared upload {s['object']}: rows {', '.join(s['data_source_ids'])} in workspaces "
            f"{', '.join(s['workspace_ids'])}; owner {s['owner_workspace_id'] or 'ambiguous'}. "
            "Delete the rows outside the owner workspace."
        )
    for r in report["non_upload_paths"]:
        lines.append(
            f"data source {r['data_source_id']} (workspace {r['workspace_id']}, kind {r['kind']}) "
            f"carries {', '.join(r['keys'])}; no reader follows it. Review and delete the row."
        )
    return lines
