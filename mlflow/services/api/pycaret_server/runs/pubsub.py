"""Cross-process pub/sub for run events (worker pods -> API pods -> WebSockets).

The event broker (``runs/broker.py``) fans events out inside ONE Python process
via ``asyncio.Queue``. With ``runs_backend=redis`` the worker that fits a model
runs in another process (a worker pod) while the WebSocket clients are
connected to API pods, so the worker's events must cross over. This module
bridges the two with one Redis pub/sub channel per run:

- **Worker side**: :func:`publish_to_redis` is called next to every in-process
  publish (``runs/logger_bridge.py``) and by ``EventBroker.close_run``. The
  worker does not know whether anyone is listening.
- **API side**: the WebSocket handler calls :func:`ensure_subscribed`. A
  daemon thread (one per watched run per process, never one per client)
  subscribes to the channel and re-publishes every message into the local
  broker, so every WebSocket of this process picks it up. With N API pods
  each pod that has a watcher runs its own thread, so any pod can serve any
  client.

Messages are wrapped in an envelope carrying the id of the publishing process
(``o``): a process never re-delivers its own events (a worker that also holds
WebSockets, or the in-process fallback, would otherwise show every event
twice). A bare event dict (older publisher) is still accepted.

The subscriber thread ends when the run is closed, when nobody in this process
watches the run any more (after a grace period), or when the database says the
run is terminal (so a lost ``run.closed`` message cannot leave a socket
hanging). Everything is a no-op unless ``PYCARET_RUNS_BACKEND=redis``; Redis
failures are logged and swallowed (live updates degrade, the stored events
still replay from the database).
"""

from __future__ import annotations

import json
import logging
import threading
import time
import uuid
from typing import Any

from pycaret_server.config import get_settings
from pycaret_server.runs.broker import event_broker

_log = logging.getLogger(__name__)

#: Identifies this process on the wire (see the module docstring).
_ORIGIN = uuid.uuid4().hex

#: Event kinds that end a run's stream.
CLOSE_KIND = "run.closed"
_TERMINAL_KINDS = frozenset({"run.succeeded", "run.failed", "run.cancelled", CLOSE_KIND})

#: Seconds a subscriber thread outlives its last local watcher, and between database checks.
IDLE_GRACE_SECONDS = 30.0
DB_CHECK_SECONDS = 5.0
_POLL_SECONDS = 1.0
#: Seconds :func:`ensure_subscribed` waits for the Redis subscription to be live.
_READY_WAIT_SECONDS = 2.0


def _channel(run_id: str) -> str:
    return f"pycaret:events:run:{run_id}"


def _enabled() -> bool:
    return get_settings().runs_backend == "redis"


_pub_lock = threading.Lock()
_pub_client: Any = None


def _publisher() -> Any:
    """Shared publishing client, with short socket timeouts (never stalls a run)."""
    global _pub_client
    with _pub_lock:
        if _pub_client is None:
            from pycaret_server.runs import queue_redis  # late import

            _pub_client = queue_redis._client(get_settings().redis_url, socket_timeout=2.0)
        return _pub_client


def _subscriber_client() -> Any:
    from pycaret_server.runs import queue_redis  # late import

    # The read deadline must exceed the poll timeout of get_message().
    return queue_redis._client(get_settings().redis_url, socket_timeout=_POLL_SECONDS + 5.0)


def publish_to_redis(run_id: str, event: dict[str, Any]) -> None:
    """Publish ``event`` to the run's Redis channel. Best-effort.

    Failures are swallowed: losing a fan-out event is preferable to failing
    the training run (the event is already stored in the database).
    """
    global _pub_client
    if not _enabled():
        return
    try:
        _publisher().publish(
            _channel(run_id), json.dumps({"o": _ORIGIN, "e": event}, default=str)
        )
    except Exception:  # noqa: BLE001
        with _pub_lock:
            _pub_client = None  # rebuild the connection next time
        _log.debug("redis fan-out failed", exc_info=True)


def publish_close_to_redis(run_id: str) -> None:
    """Tell every other process that the run's stream is over."""
    publish_to_redis(run_id, {"kind": CLOSE_KIND})


# run_id -> monotonic time of the last ensure_subscribed(); presence = thread alive.
_subscribed: dict[str, float] = {}
_subscribed_lock = threading.Lock()


def ensure_subscribed(run_id: str) -> None:
    """Start (once per process and run) the Redis -> local broker bridge.

    Call it from a worker thread (it may wait up to two seconds for the
    subscription to be live, so that no event published after it returns is
    missed) and BEFORE replaying the stored events. Idempotent.
    """
    if not _enabled():
        return
    with _subscribed_lock:
        already = run_id in _subscribed
        _subscribed[run_id] = time.monotonic()
        if already:
            return
        ready = threading.Event()
        t = threading.Thread(
            target=_subscriber, args=(run_id, ready), name=f"run-events-{run_id[:8]}", daemon=True
        )
        t.start()
    ready.wait(_READY_WAIT_SECONDS)


def _run_is_terminal(run_id: str) -> bool:
    from pycaret_server.db import Run, get_session

    with get_session() as s:
        run = s.get(Run, run_id)
        return run is None or run.status in ("succeeded", "failed", "cancelled")


def _should_stop(run_id: str, last_db_check: float) -> tuple[bool, float]:
    """``(stop, new_last_db_check)``; the stop decision is taken under the lock."""
    now = time.monotonic()
    if now - last_db_check >= DB_CHECK_SECONDS:
        last_db_check = now
        try:
            if _run_is_terminal(run_id):
                event_broker.close_run(run_id, propagate=False)
                return True, last_db_check
        except Exception:  # noqa: BLE001 - a database blip must not end the bridge
            _log.debug("run status check failed for %s", run_id, exc_info=True)
    with _subscribed_lock:
        touched = _subscribed.get(run_id, 0.0)
        if event_broker.subscriber_count(run_id) == 0 and now - touched > IDLE_GRACE_SECONDS:
            _subscribed.pop(run_id, None)
            return True, last_db_check
    return False, last_db_check


def _deliver(run_id: str, raw: Any) -> bool:
    """Hand one wire message to the local broker; ``True`` when the run is over."""
    try:
        msg = json.loads(raw)
    except Exception:  # noqa: BLE001
        return False
    if isinstance(msg, dict) and "e" in msg and "o" in msg:
        if msg["o"] == _ORIGIN:
            return False  # our own publish, already delivered locally
        event = msg["e"]
    else:
        event = msg  # bare event from an older publisher
    if not isinstance(event, dict):
        return False
    kind = event.get("kind")
    if kind == CLOSE_KIND:
        event_broker.close_run(run_id, propagate=False)
        return True
    event_broker.publish(run_id, event)
    if kind in _TERMINAL_KINDS:
        event_broker.close_run(run_id, propagate=False)
        return True
    return False


def _subscriber(run_id: str, ready: threading.Event) -> None:
    """Blocking loop (own thread): Redis -> local broker, until the run is over."""
    pubsub = None
    try:
        client = _subscriber_client()
        pubsub = client.pubsub(ignore_subscribe_messages=True)
        pubsub.subscribe(_channel(run_id))
        ready.set()
        last_db_check = time.monotonic()
        while True:
            msg = pubsub.get_message(timeout=_POLL_SECONDS)
            if msg is not None and msg.get("type") == "message":
                if _deliver(run_id, msg.get("data")):
                    return
            stop, last_db_check = _should_stop(run_id, last_db_check)
            if stop:
                return
    except Exception:  # noqa: BLE001
        _log.debug("redis subscriber for %s ended", run_id, exc_info=True)
    finally:
        ready.set()
        with _subscribed_lock:
            _subscribed.pop(run_id, None)
        if pubsub is not None:
            try:
                pubsub.close()
            except Exception:  # noqa: BLE001
                pass
