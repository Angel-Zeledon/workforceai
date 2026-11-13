"""Test-suite infrastructure: deadline scaling and the clean-exit guard (P6)."""

from __future__ import annotations

import subprocess
import sys
import textwrap
import time
from pathlib import Path

import pytest
from _timeouts import ENV_VAR, scaled, scaled_s, timeout_factor

TESTS_DIR = Path(__file__).resolve().parent


@pytest.mark.parametrize(
    ("raw", "expected"),
    [(None, 1.0), ("", 1.0), ("2.5", 2.5), ("3", 3.0), ("abc", 1.0), ("0", 1.0), ("-2", 1.0)],
)
def test_timeout_factor_parsing(monkeypatch, raw, expected) -> None:
    if raw is None:
        monkeypatch.delenv(ENV_VAR, raising=False)
    else:
        monkeypatch.setenv(ENV_VAR, raw)
    assert timeout_factor() == expected


def test_scaled_helpers(monkeypatch) -> None:
    monkeypatch.delenv(ENV_VAR, raising=False)
    assert scaled(120) == 120.0 and scaled_s(120) == 120
    monkeypatch.setenv(ENV_VAR, "1.5")
    assert scaled(120) == 180.0
    assert scaled_s(7) == 11  # 10.5 rounds up so the wait is never shorter


def _run_py(code: str, timeout: float = 60) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-c", textwrap.dedent(code)],
        cwd=TESTS_DIR,
        capture_output=True,
        text=True,
        timeout=timeout,
    )


def test_exit_watchdog_forces_exit_with_session_status() -> None:
    """A non-daemon thread that never ends would hang interpreter exit forever."""
    start = time.monotonic()
    proc = _run_py(
        """
        import sys, threading
        sys.path.insert(0, ".")
        import conftest
        threading.Thread(target=threading.Event().wait, name="stuck").start()
        conftest._arm_exit_watchdog(1.0, 0)
        """
    )
    assert proc.returncode == 0, proc.stderr
    assert time.monotonic() - start < 45
    assert "forcing exit" in proc.stderr
    assert "stuck" in proc.stderr or "Thread" in proc.stderr  # stack dump present


def test_exit_watchdog_preserves_failing_status() -> None:
    proc = _run_py(
        """
        import sys, threading
        sys.path.insert(0, ".")
        import conftest
        threading.Thread(target=threading.Event().wait).start()
        conftest._arm_exit_watchdog(1.0, 1)
        """
    )
    assert proc.returncode == 1


def test_stop_loky_workers_kills_pool() -> None:
    proc = _run_py(
        """
        import sys
        sys.path.insert(0, ".")
        import conftest
        from joblib.externals.loky import get_reusable_executor
        ex = get_reusable_executor(max_workers=2)
        assert ex.submit(sum, [1, 2]).result() == 3
        procs = list(ex._processes.values())
        assert procs
        conftest._stop_loky_workers()
        assert all(not p.is_alive() for p in procs), "loky workers survived"
        print("ok")
        """,
        timeout=120,
    )
    assert proc.returncode == 0, proc.stderr
    assert "ok" in proc.stdout
