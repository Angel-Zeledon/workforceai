"""Web path of an entity. The entity registry (``pycaret_server.entities``) wins once it exists."""

from __future__ import annotations

from typing import Any

from pycaret_server.activity import catalog


def path_for(
    kind: str | None,
    entity_id: str | None,
    *,
    workspace_id: str | None,
    project_id: str | None = None,
) -> str | None:
    """``/runs/<id>``-style path, or ``None`` when the kind has no page or a part is missing."""
    if not kind or not entity_id:
        return None
    try:  # seam: entity-graph ships ``entities.url_for(kind, id, workspace_id=..., project_id=...)``
        from pycaret_server import entities as _entities  # type: ignore[attr-defined]

        fn: Any = getattr(_entities, "url_for", None)
        if callable(fn):
            hit = fn(kind, entity_id, workspace_id=workspace_id, project_id=project_id)
            if hit:
                return str(hit)[:300]
    except ImportError:
        pass
    except Exception:  # noqa: BLE001 - a link is decorative
        pass
    tpl = catalog.WEB_PATHS.get(kind)
    if tpl is None:
        return None
    if "{ws}" in tpl and not workspace_id:
        return None
    if "{project}" in tpl and not project_id:
        # Without the project the best page is the workspace one.
        return f"/workspaces/{workspace_id}" if workspace_id else None
    return tpl.format(ws=workspace_id or "", id=entity_id, project=project_id or "")[:300]
