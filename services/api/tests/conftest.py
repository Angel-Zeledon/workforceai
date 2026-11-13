"""Shared test-suite setup.

Auto-fixtures that run for every test module:

- ``_reset_singletons_between_tests`` — clears the process-wide caches that
  Phase 1 (crypto, object store, orchestrator) introduced so each test
  starts with a fresh resolution from its monkeypatched settings.

Individual test files still own their per-test fixtures (``client``,
``tmp_path``, etc.). This conftest only guards the global state.

Slow machines — ``PYCARET_TEST_TIMEOUT_FACTOR``
    Every end-to-end wait on a training run / trial / batch job goes through
    ``_timeouts.scaled`` (or ``scaled_s`` for ``?timeout_s=`` query strings).
    Set ``PYCARET_TEST_TIMEOUT_FACTOR=3`` (default ``1``) to triple every
    deadline when the box is loaded (CI, many parallel agents). New e2e tests
    must use the helper instead of a bare ``120``.

Clean exit on Windows — ``PYCARET_TEST_EXIT_GRACE_S``
    Training runs fan out over joblib's *loky* reusable process pool. Its
    worker processes outlive the tests, and at interpreter exit loky's atexit
    hook joins the executor-manager thread, which waits on those workers
    (and ``concurrent.futures`` joins any orchestrator thread still training).
    On Windows that join has been seen to hang forever after a green run.
    At session end this conftest therefore (1) signals cancellation to any
    in-flight orchestrator run and stops its pool without waiting, (2) shuts
    the loky executor down with ``kill_workers=True``, and (3) arms a daemon
    watchdog: if the interpreter has not exited ``PYCARET_TEST_EXIT_GRACE_S``
    seconds later (default 30, scaled by the timeout factor; ``0`` disables)
    it dumps every thread's stack to stderr, kills leftover child processes
    and hard-exits with pytest's own exit status, so a passing run still
    reports success.
"""

from __future__ import annotations

import faulthandler
import os
import sys
import threading
import time

import pytest
from _timeouts import scaled

_EXIT_GRACE_ENV = "PYCARET_TEST_EXIT_GRACE_S"
_session_exitstatus = 0


@pytest.fixture(autouse=True)
def _reset_singletons_between_tests():
    """Drop cached singletons between tests so each fixture's env vars take effect.

    Without this, the FIRST test's ``settings.artifact_dir`` is captured
    by the ObjectStore singleton and every later test ends up writing
    pickles into a stale tmp directory (which the test runner then
    cleans up, breaking downstream reads).
    """
    # Pre-test: clear anything held from a prior module's fixture.
    try:
        from pycaret_server.storage import reset_for_tests as reset_storage

        reset_storage()
    except Exception:  # noqa: BLE001
        pass
    try:
        from pycaret_server.crypto import reset_for_tests as reset_crypto

        reset_crypto()
    except Exception:  # noqa: BLE001
        pass
    yield
    # Post-test: same drill so the next test starts clean.
    try:
        from pycaret_server.storage import reset_for_tests as reset_storage

        reset_storage()
    except Exception:  # noqa: BLE001
        pass


# ------------------------------------------------------------ clean exit


def _exit_grace_s() -> float:
    raw = os.environ.get(_EXIT_GRACE_ENV, "").strip()
    try:
        base = float(raw) if raw else 30.0
    except ValueError:
        base = 30.0
    return scaled(base) if base > 0 else 0.0


def _stop_orchestrator_pool() -> None:
    """Cancel in-flight runs and stop the run pool without blocking on them."""
    mod = sys.modules.get("pycaret_server.runs.orchestrator")
    orch = getattr(mod, "_orchestrator", None) if mod is not None else None
    if orch is None:
        return
    try:
        for ev in list(getattr(orch, "_cancel_events", {}).values()):
            ev.set()
        orch._executor.shutdown(wait=False, cancel_futures=True)
    except Exception:  # noqa: BLE001 — best effort at teardown
        pass


def _stop_loky_workers() -> None:
    """Kill loky's reusable worker processes so atexit has nothing to join.

    Only touches an executor that already exists — never imports joblib or
    spawns a pool just to shut it down.
    """
    mod = sys.modules.get("joblib.externals.loky.reusable_executor")
    executor = getattr(mod, "_executor", None) if mod is not None else None
    if executor is None:
        return
    try:
        executor.shutdown(wait=True, kill_workers=True)
    except Exception:  # noqa: BLE001 — best effort at teardown
        pass


def _kill_child_processes() -> None:
    try:
        import psutil
    except ImportError:
        return
    try:
        children = psutil.Process().children(recursive=True)
    except Exception:  # noqa: BLE001
        return
    for child in children:
        try:
            child.kill()
        except Exception:  # noqa: BLE001
            pass


def _arm_exit_watchdog(grace_s: float, exitstatus: int) -> None:
    """Hard-exit with ``exitstatus`` if interpreter shutdown outlives ``grace_s``.

    A daemon thread keeps running while the main thread is blocked joining
    non-daemon threads / running atexit hooks, which is exactly where the
    Windows hang sits.
    """

    def _guard() -> None:
        time.sleep(grace_s)
        err = sys.__stderr__
        try:
            if err is not None:
                err.write(
                    f"\n[conftest] interpreter still alive {grace_s:.0f}s after the "
                    f"session ended; dumping threads and forcing exit "
                    f"(status {exitstatus}). Tune with {_EXIT_GRACE_ENV}.\n"
                )
                faulthandler.dump_traceback(file=err, all_threads=True)
                err.flush()
        except Exception:  # noqa: BLE001
            pass
        _kill_child_processes()
        os._exit(exitstatus)

    threading.Thread(target=_guard, name="pyc-test-exit-watchdog", daemon=True).start()


def pytest_sessionfinish(session: pytest.Session, exitstatus: int) -> None:
    global _session_exitstatus
    _session_exitstatus = int(exitstatus)


def pytest_unconfigure(config: pytest.Config) -> None:
    grace = _exit_grace_s()
    if grace > 0:
        # Arm first: the shutdowns below can themselves block on a stuck worker.
        _arm_exit_watchdog(grace, _session_exitstatus)
    _stop_orchestrator_pool()
    _stop_loky_workers()
