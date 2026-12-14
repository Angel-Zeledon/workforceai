"""Inbox, activity feed, unified approvals and "watch" (package ``inbox-activity``).

Other packages record what happened with one call, and never import anything else from here::

    try:
        from pycaret_server.activity import emit as _emit
    except ImportError:  # the package is not on this branch yet
        def _emit(*args, **kwargs):
            return None

    _emit("dashboard.published", workspace_id=ws, entity_kind="dashboard", entity_id=d.id,
          entity_name=d.name, actor_id=user.id, notify=[...], notify_category="request")

The signature of :func:`emit` is stable (see its docstring). It never raises and uses its own
database session, so it is safe to call after (or instead of) a webhook.
"""

from __future__ import annotations

from collections.abc import Iterable


def emit(
    verb: str,
    *,
    workspace_id: str | None,
    entity_kind: str | None = None,
    entity_id: str | None = None,
    entity_name: str | None = None,
    actor_id: str | None = None,
    actor_label: str | None = None,
    project_id: str | None = None,
    summary: str | None = None,
    severity: str | None = None,
    category: str | None = None,
    payload: dict | None = None,
    notify: Iterable[str] = (),
    notify_category: str | None = None,
    owners: Iterable[str] = (),
    link: str | None = None,
) -> str | None:
    """Record an event and put it in the inbox of whoever should see it; returns the event id.

    See :func:`pycaret_server.activity.service.emit` for what each argument means. Imported lazily:
    the database package imports this one for its tables, so nothing heavy may load at import time.
    """
    from pycaret_server.activity import service

    return service.emit(
        verb,
        workspace_id=workspace_id,
        entity_kind=entity_kind,
        entity_id=entity_id,
        entity_name=entity_name,
        actor_id=actor_id,
        actor_label=actor_label,
        project_id=project_id,
        summary=summary,
        severity=severity,
        category=category,
        payload=payload,
        notify=notify,
        notify_category=notify_category,
        owners=owners,
        link=link,
    )


__all__ = ["emit"]
