"""How scale's ``ExecutionBackend`` (``scale/backends.py``, another branch) targets a compute pool.

The protocol there is ``name``, ``check()``, ``describe()``, ``map(fn, items)`` and
``map_predict(model_blob, inputs)``. :class:`PoolExecutionBackend` has the same shape, so the
integrator registers it as the ``kubernetes`` backend (``scale.backends.get_backend``) with::

    PoolExecutionBackend(session_factory, workspace_id, pool_id)

``check`` / ``describe`` work today (pool enabled, cluster reachable, room for nodes).
``map`` / ``map_predict`` need a way to ship a task to a node: the pool nodes are compute
agents, so the natural carrier is a new agent work kind (``scale_task``: a pickled
callable + one item in, a pickled result out, both through the agent upload / download
routes) that the scale branch defines together with its serializer. :meth:`submit_tasks`
is the server side of that seam: it queues one unbound ``queue="pool"`` job per item, the
scaler places them like any other pool work, and the caller polls the jobs. Until the
agent side exists ``map`` raises ``compute_backend_not_wired`` instead of silently running
the work on the API server.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from typing import Any

from fastapi import status

from pycaret_server.errors import ApiError

TASK_KIND = "scale_task"


def _not_wired() -> ApiError:
    return ApiError(
        status.HTTP_501_NOT_IMPLEMENTED, "compute_backend_not_wired",
        "running this work on a compute pool is not available on this server yet",
    )


class PoolExecutionBackend:
    name = "kubernetes"

    def __init__(self, session_factory: Callable[[], Any], workspace_id: str, pool_id: str) -> None:
        self._sf = session_factory
        self.workspace_id = workspace_id
        self.pool_id = pool_id

    def _pool(self, db: Any) -> Any:
        from pycaret_server.compute.service import usable_pool

        return usable_pool(db, self.workspace_id, self.pool_id, "automl")

    def check(self) -> None:
        """Raise a coded error when the pool cannot take work (off, wrong purpose, gone)."""
        with self._sf() as db:
            self._pool(db)

    def describe(self) -> dict[str, Any]:
        try:
            with self._sf() as db:
                pool = self._pool(db)
                from pycaret_server.compute.scaler import active_nodes

                nodes = len(active_nodes(db, pool.id))
                return {"name": self.name, "available": True,
                        "detail": f"pool {pool.name}: {nodes} of {pool.max_nodes} nodes up"}
        except ApiError as exc:
            return {"name": self.name, "available": False, "detail": exc.code}

    def submit_tasks(self, payloads: list[dict[str, Any]], *, project_id: str | None = None,
                     run_id: str | None = None) -> list[str]:
        """Queue one pool job per payload (``kind=scale_task``); returns the job ids."""
        from pycaret_server.db import Job

        with self._sf() as db:
            self._pool(db)
            ids = []
            for i, p in enumerate(payloads):
                job = Job(
                    kind=TASK_KIND, status="queued", run_id=run_id, payload={**p, "index": i},
                    attempts=0, max_attempts=1, queue="pool",
                    requested_resources={"pool_id": self.pool_id, "workspace_id": self.workspace_id,
                                         "project_id": project_id},
                    agent_id=None,
                )
                db.add(job)
                db.flush()
                ids.append(job.id)
            db.commit()
            return ids

    def map(self, fn: Callable[[Any], Any], items: Iterable[Any]) -> list[Any]:
        self.check()
        raise _not_wired()

    def map_predict(self, model_blob: bytes, inputs: list[bytes]) -> list[Any]:
        self.check()
        raise _not_wired()
