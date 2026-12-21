"""Phase 1 Redis-backed Job queue adapter.

Thin shim around ``redis-py``. The schema is:

- One Redis LIST per queue name (``pycaret:queue:default``,
  ``pycaret:queue:gpu``, etc.). LPUSH on enqueue, BRPOP on dequeue.
  Short work of ``default`` has its own list, read before the trainings.
- One Redis HASH per Job id (``pycaret:job:<id>``) — used only for the
  visibility timeout / heartbeat extension. The authoritative state
  lives in the Postgres ``jobs`` table.

The worker entrypoint (``pycaret-worker serve``) BLPOPs from its queues
and looks the Job up in the DB. If a worker dies mid-job, any worker
finds the Job in ``running`` with a stale ``heartbeat_at`` and queues a
training again (``worker.recover_lost_jobs``).

``redis-py`` is an optional dependency — kept out of the main install
so SQLite-only dev paths don't pull it in. ``pip install pycaret-server[redis]``
brings it in for prod.
"""

from __future__ import annotations

from typing import Any

#: Seconds by which a connection's socket read deadline must exceed the
#: server-side timeout of the blocking command it is waiting on.
#:
#: ``redis-py`` >= 6 defaults ``socket_timeout`` to 5s, which is exactly the
#: worker's default ``BRPOP`` timeout. Both deadlines then expire on the same
#: tick and the client tears the read down at the instant the server is about
#: to answer ``nil`` — so every idle poll raised instead of returning None.
#: The margin is added to the caller's timeout rather than hard-coded as an
#: absolute value so the two stay related if the poll interval ever changes.
_SOCKET_TIMEOUT_MARGIN_SECONDS = 5.0


def _socket_timeout_for(blocking_timeout: float) -> float:
    """Return the socket read deadline to use for a blocking command.

    Always strictly greater than ``blocking_timeout`` so the server gets the
    chance to answer its own timeout before the client gives up on the read.

    Parameters
    ----------
    blocking_timeout : float
        The server-side timeout, in seconds, handed to the blocking command.

    Returns
    -------
    float
        Socket read deadline in seconds.
    """
    return max(blocking_timeout, 0.0) + _SOCKET_TIMEOUT_MARGIN_SECONDS


def _client(redis_url: str, *, socket_timeout: float | None = None) -> Any:
    """Return a connected redis.Redis. Late import keeps ``redis`` optional.

    Parameters
    ----------
    redis_url : str
        Connection URL.
    socket_timeout : float or None, optional
        Socket read deadline in seconds. ``None`` (the default) leaves
        ``redis-py``'s own default in place — passing ``None`` through
        explicitly would mean "block forever", which is a different and much
        worse failure mode for the non-blocking callers here.

    Returns
    -------
    Any
        A ``redis.Redis`` instance.
    """
    import redis  # type: ignore[import-not-found]

    extra: dict[str, Any] = {} if socket_timeout is None else {"socket_timeout": socket_timeout}
    return redis.Redis.from_url(redis_url, decode_responses=True, **extra)


def _queue_key(queue: str) -> str:
    return f"pycaret:queue:{queue}"


def _keys_of(queue: str) -> list[str]:
    """The lists behind ``queue``, in the order a worker reads them.

    A training puts one job per model on ``default``, so a prediction or a
    data refresh used to wait for all of them. Short work has its own list,
    read first by every worker of ``default``.
    """
    if queue == "default":
        return [_queue_key("default:short"), _queue_key("default")]
    return [_queue_key(queue)]


def enqueue_job(
    job_id: str, *, queue: str = "default", redis_url: str, training: bool = False
) -> None:
    """LPUSH a job id onto its queue. Workers BRPOP from the right side.

    ``training`` marks the long jobs of a training, which wait behind the rest.
    """
    client = _client(redis_url)
    keys = _keys_of(queue)
    client.lpush(keys[-1] if training else keys[0], job_id)


def dequeue_job(queues: list[str], *, redis_url: str, timeout: float = 5.0) -> str | None:
    """BRPOP across ``queues``; return the job id or None on timeout.

    Order matters: when multiple queues have work, the first one in the
    list wins. Phase 14's worker class routing uses this — a GPU worker
    lists ``[gpu, default]`` and only steals from default when its own
    queue is empty.

    The connection gets a socket read deadline derived from ``timeout`` (see
    :func:`_socket_timeout_for`) so the client outlives the ``BRPOP`` it is
    waiting on. ``redis.exceptions.TimeoutError`` is still caught and folded
    into the documented ``None`` return, because a socket deadline can only
    ever be *later* than the server's, never guaranteed to be reached second
    under clock skew or a stalled event loop. The catch is deliberately
    narrow: ``redis.exceptions.ConnectionError`` is a sibling class, not a
    subclass, so a genuinely unreachable Redis still propagates to the
    worker instead of masquerading as an idle queue.

    Parameters
    ----------
    queues : list of str
        Queue names, highest priority first.
    redis_url : str
        Connection URL.
    timeout : float, optional
        Server-side ``BRPOP`` timeout in seconds. Must be positive; ``BRPOP``
        reads 0 as "block forever", which a worker cannot use because it has
        to return to its stop-flag check.

    Returns
    -------
    str or None
        The job id, or None if no queue produced work before ``timeout``.
    """
    import redis  # type: ignore[import-not-found]

    client = _client(redis_url, socket_timeout=_socket_timeout_for(timeout))
    keys = [key for q in queues for key in _keys_of(q)]
    try:
        res = client.brpop(keys, timeout=timeout)  # type: ignore[arg-type]
    except redis.exceptions.TimeoutError:
        return None
    if res is None:
        return None
    _key, job_id = res
    return job_id


def heartbeat(job_id: str, *, ttl_seconds: int = 60, redis_url: str) -> None:
    """Refresh a Job's visibility timeout. Called periodically by workers
    so a long-running job isn't reclaimed mid-flight.

    Stored as a key with TTL so a crashed worker's heartbeat naturally
    expires and the next worker can take over.
    """
    client = _client(redis_url)
    client.set(f"pycaret:job:{job_id}:heartbeat", "1", ex=ttl_seconds)


def is_healthy(redis_url: str) -> bool:
    """Quick liveness check used by the ``doctor`` CLI command."""
    try:
        client = _client(redis_url)
        return bool(client.ping())
    except Exception:  # noqa: BLE001
        return False
