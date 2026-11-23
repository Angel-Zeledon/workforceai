"""Replay one repro fixture through the production trial path.

    python replay.py fixtures/rc01-valueerror-trial.json

Prints the harness result (outcome / stage / exception / frame). Exit code 0 when the
combo is OK or HANDLED, 1 otherwise, so a fixed bug flips the exit code.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))


def main() -> int:
    import harness

    fx = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    combo = harness.Combo(**fx["combo"])
    res = harness.run_combo(harness.World(), combo)
    res.pop("combo", None)
    print(json.dumps(res, indent=1, default=str))
    return 0 if res["outcome"] in ("OK", "HANDLED") else 1


if __name__ == "__main__":
    code = main()
    sys.stdout.flush()
    import os

    os._exit(code)
