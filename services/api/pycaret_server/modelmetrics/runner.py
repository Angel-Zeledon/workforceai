"""Agent-side check of a Python metric (``python -m pycaret_server.modelmetrics.runner --spec JSON``).

Runs inside a dltrain job on a compute agent, never on the API server. It imports the user's function
from the environment, calls it on fixed sample answers and prints one ``@@CHK`` line.
"""

from __future__ import annotations

import argparse
import importlib
import json
import math
import sys


def _sample(task: str):
    import numpy as np

    rng = np.random.default_rng(0)
    if task == "regression":
        y = rng.normal(10, 3, 200)
        return y, y + rng.normal(0, 1, 200), None
    y = rng.integers(0, 2, 200)
    score = np.clip(y * 0.6 + rng.normal(0.2, 0.25, 200), 0, 1)
    return y, (score >= 0.5).astype(int), score


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--spec", required=True)
    spec = json.loads(ap.parse_args(argv).spec)
    out: dict = {"ok": False}
    try:
        module, func = str(spec["entrypoint"]).split(":", 1)
        fn = getattr(importlib.import_module(module), func)
        y_true, y_pred, y_score = _sample(str(spec.get("task") or "classification"))
        second = y_score if spec.get("target") == "proba" and y_score is not None else y_pred
        value = float(fn(y_true, second))
        out = {"ok": math.isfinite(value), "value": value if math.isfinite(value) else None}
        if not out["ok"]:
            out["error"] = "the function returned a value that is not a finite number"
    except Exception as exc:  # noqa: BLE001 - reported to the user, not raised
        out["error"] = f"{type(exc).__name__}: {exc}"[:500]
    print("@@CHK " + json.dumps(out), flush=True)
    return 0 if out.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
