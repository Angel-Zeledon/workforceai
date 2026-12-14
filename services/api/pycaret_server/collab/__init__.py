"""Live co-editing of notebooks (``collab-notebooks``).

The CRDT itself (Yjs, MIT) runs in the browser. This package is a small relay around it:

* :mod:`~pycaret_server.collab.hub` — one room per notebook, authenticated sockets, presence;
* :mod:`~pycaret_server.collab.store` — the append-only log of CRDT updates (opaque bytes) and its
  compaction; the server never needs to understand an update, so no CRDT library runs here;
* :mod:`~pycaret_server.collab.comments` — threaded comments on cells;
* :mod:`~pycaret_server.collab.access` — who may read or edit a notebook (resource access when
  ``perm-coherence`` is installed, project roles otherwise);
* :mod:`~pycaret_server.collab.limits` — evaluation caps.

Off by default (``PYCARET_COLLAB_ENABLED``): the 4-core VPS runs no extra service until asked to.
"""
