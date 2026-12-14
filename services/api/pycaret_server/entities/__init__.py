"""The entity graph: one registry of everything a workspace holds, how it links, how it is found.

* :mod:`~pycaret_server.entities.registry` - every kind (model, name, page, permission).
* :func:`link` - record that one entity feeds or uses another; every package calls this.
* :mod:`~pycaret_server.entities.graph` - the edges the database implies, names and pages for nodes.
* :mod:`~pycaret_server.entities.search` - global, authorization-filtered search.
"""

from __future__ import annotations

from pycaret_server.entities import models as _models  # noqa: F401  (indexes of the lineage table)
from pycaret_server.entities.links import link, links_of, ref, unlink, workspace_of
from pycaret_server.entities.registry import REGISTRY, EntityKind, get, kind_ids, register

__all__ = [
    "REGISTRY",
    "EntityKind",
    "get",
    "kind_ids",
    "link",
    "links_of",
    "ref",
    "register",
    "unlink",
    "workspace_of",
]
