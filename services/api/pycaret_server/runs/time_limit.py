"""Stop a training thread that runs past its wall-clock budget.

Training runs inside a thread (the in-process executor) or the worker's main
thread, so it cannot simply be killed. :func:`limited` arms a timer and, at
the deadline:

1. calls ``on_timeout`` (which writes the coded failure to the trial, so the
   user sees it at once and the run moves on);
2. raises :class:`TrainingTimeExceeded` inside the training thread. Python
   delivers it at the next bytecode, which is enough for almost every
   estimator (folds, boosting rounds, search candidates);
3. when the thread is still busy ``grace`` seconds later (one long native
   call) and this is a dedicated worker process, exits the process. The
   supervisor (compose ``restart: unless-stopped``) starts a fresh worker.

With no budget it does nothing at all.
"""

from __future__ import annotations

import ctypes
import logging
import os
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager

from pycaret_server.billing.account_limits import TrainingBudget, TrainingTimeExceeded

_log = logging.getLogger(__name__)

#: Seconds a training thread gets to notice the timeout before a dedicated
#: worker process is replaced.
HARD_STOP_GRACE_SECONDS = 60.0
#: Exit code of a worker that replaced itself (EX_TEMPFAIL).
HARD_STOP_EXIT_CODE = 75

_dedicated_worker = False


def set_dedicated_worker(value: bool = True) -> None:
    """Mark this process as a worker that runs one job at a time.

    Only such a process may exit to stop a stuck native call: in the API
    process that would take every other request down with it.
    """
    global _dedicated_worker
    _dedicated_worker = value


class _Interrupted(BaseException):
    """Delivered to the training thread; a ``BaseException`` so that engine
    code catching ``Exception`` around one candidate cannot swallow it."""


def _raise_in(thread_id: int) -> None:
    ctypes.pythonapi.PyThreadState_SetAsyncExc(
        ctypes.c_ulong(thread_id), ctypes.py_object(_Interrupted)
    )


def _clear_pending(thread_id: int) -> None:
    """Drop an exception set for ``thread_id`` that it has not raised yet."""
    ctypes.pythonapi.PyThreadState_SetAsyncExc(ctypes.c_ulong(thread_id), None)


def _hard_exit() -> None:  # pragma: no cover - replaced in tests
    os._exit(HARD_STOP_EXIT_CODE)


@contextmanager
def limited(
    budget: TrainingBudget,
    on_timeout: Callable[[TrainingTimeExceeded], None] | None = None,
    *,
    grace: float | None = None,
) -> Iterator[None]:
    """Run the block for at most ``budget.seconds``; raise the coded error after."""
    if budget.seconds is None:
        yield
        return
    ident = threading.get_ident()
    lock = threading.Lock()
    state = {"fired": False, "done": False}
    error = budget.error()
    timers: list[threading.Timer] = []

    def start(seconds: float, fn: Callable[[], None]) -> None:
        t = threading.Timer(max(0.01, seconds), fn)
        t.daemon = True
        timers.append(t)
        t.start()

    def hard_stop() -> None:
        with lock:
            if state["done"]:
                return
        _log.error("training did not stop after its time limit; replacing this worker")
        _hard_exit()

    def fire() -> None:
        with lock:
            if state["done"]:
                return
            state["fired"] = True
        if on_timeout is not None:
            try:
                on_timeout(error)
            except Exception:  # noqa: BLE001 - the stop itself must still happen
                _log.exception("could not record a training timeout")
        with lock:
            if state["done"]:
                return
            _raise_in(ident)
        if _dedicated_worker:
            start(HARD_STOP_GRACE_SECONDS if grace is None else grace, hard_stop)

    def settle() -> None:
        # After ``done`` no exception can be set any more; one already set but
        # not raised yet is dropped, so it can never surface in later code.
        with lock:
            state["done"] = True
            if state["fired"]:
                _clear_pending(ident)
        for t in timers:
            t.cancel()

    start(budget.seconds, fire)
    try:
        try:
            yield
        finally:
            settle()
    except _Interrupted:
        settle()  # it may have landed inside the first ``settle``
        raise error from None
    except Exception:
        if state["fired"]:
            raise error from None
        raise
    if state["fired"]:
        raise error
