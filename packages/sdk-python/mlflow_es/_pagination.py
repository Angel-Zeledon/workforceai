"""Pagination that works against today's API and tomorrow's.

Today every list endpoint returns either a bare JSON array or an envelope
``{"items": [...]}`` with no cursor. The versioned public API is expected to
add cursors. :func:`paginate` accepts all of these shapes, so iterators written
now keep working when the server starts paging:

* bare list ................................ one page, done
* ``{"items": [...]}`` ..................... one page, done
* ``{"items": [...], "next_cursor": "c"}`` . re-request with ``?cursor=c``
* ``{"items": [...], "next": "<url>"}`` .... follow the URL
"""

from __future__ import annotations

from collections.abc import Callable, Iterator, Mapping
from typing import Any, TypeVar

from mlflow_es._http import HTTPTransport

T = TypeVar("T")

_ITEM_KEYS = ("items", "data", "results")
_CURSOR_KEYS = ("next_cursor", "cursor")


def _split_page(body: Any) -> tuple[list[Any], str | None, str | None]:
    """Return ``(items, next_cursor, next_url)`` for any supported page shape."""
    if isinstance(body, list):
        return body, None, None
    if not isinstance(body, dict):
        return [], None, None
    items: list[Any] = []
    for key in _ITEM_KEYS:
        if isinstance(body.get(key), list):
            items = body[key]
            break
    cursor = next((body[k] for k in _CURSOR_KEYS if body.get(k)), None)
    next_url = body.get("next") if isinstance(body.get("next"), str) else None
    return items, cursor, next_url


def paginate(
    http: HTTPTransport,
    path: str,
    parse: Callable[[dict[str, Any]], T],
    *,
    params: Mapping[str, Any] | None = None,
    page_size: int | None = None,
    max_pages: int = 10_000,
) -> Iterator[T]:
    """Yield parsed items across every page of a list endpoint.

    ``page_size`` is sent as ``limit`` and only matters once the server pages;
    endpoints that ignore it simply return everything in one page.
    """
    query: dict[str, Any] = dict(params or {})
    if page_size is not None:
        query["limit"] = page_size
    target = path
    for _ in range(max_pages):
        body = http.json("GET", target, params=query)
        items, cursor, next_url = _split_page(body)
        for item in items:
            yield parse(item)
        if next_url:
            target, query = next_url, {}
        elif cursor:
            query = {**query, "cursor": cursor}
        else:
            return
