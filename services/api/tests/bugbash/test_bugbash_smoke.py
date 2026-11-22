"""Opt-in smoke of the Studio combination bug-bash (skipped unless BUGBASH=1).

    BUGBASH=1 pytest services/api/tests/bugbash -q

It runs a handful of combos in-process and only asserts that nothing is a
CRASH / WRONG / HANG *outside* the known-open list in ``KNOWN``. The full
sweep is ``run_bugbash.py`` (see its docstring).
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(
    os.environ.get("BUGBASH") != "1", reason="opt-in: set BUGBASH=1 to run the bug-bash smoke"
)

sys.path.insert(0, str(Path(__file__).resolve().parent))

#: combos known to fail today (see task-bugbash-report.md); remove as they get fixed.
KNOWN: set[str] = set()


def test_smoke_combos() -> None:
    import combos
    import harness

    world = harness.World()
    wanted = set(combos.SMOKE)
    bad = []
    for c in combos.build_all():
        if c.id not in wanted:
            continue
        res = harness.run_combo(world, c)
        if res["outcome"] in ("CRASH", "WRONG", "HANG") and c.id not in KNOWN:
            bad.append((c.id, res["outcome"], res["exc_type"], res["message"]))
    assert not bad, bad
