"""Agent-side check of a bring-your-own estimator (``python -m pycaret_server.byoest.runner --spec JSON``).

Runs inside a dltrain job on a compute agent. It imports the class, fits it on a small synthetic
table and prints one ``@@CHK`` line with what the platform needs to know (parameters it exposes).
"""

from __future__ import annotations

import argparse
import importlib
import json
import sys


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--spec", required=True)
    spec = json.loads(ap.parse_args(argv).spec)
    out: dict = {"ok": False}
    try:
        import numpy as np

        module, name = str(spec["entrypoint"]).split(":", 1)
        cls = getattr(importlib.import_module(module), name)
        est = cls(**dict(spec.get("params") or {}))
        for attr in ("fit", "predict", "get_params", "set_params"):
            if not callable(getattr(est, attr, None)):
                raise TypeError(f"the class has no {attr}(): it must be scikit-learn compatible")
        rng = np.random.default_rng(0)
        x = rng.normal(size=(120, 4))
        if spec.get("task") == "regression":
            y = x[:, 0] * 2 + rng.normal(0, 0.1, 120)
        else:
            y = (x[:, 0] + rng.normal(0, 0.3, 120) > 0).astype(int)
        est.fit(x, y)
        pred = np.asarray(est.predict(x))
        if pred.shape[0] != 120:
            raise ValueError("predict() must return one answer per row")
        out = {
            "ok": True,
            "details": {
                "params": sorted(est.get_params().keys())[:60],
                "has_predict_proba": callable(getattr(est, "predict_proba", None)),
            },
        }
    except Exception as exc:  # noqa: BLE001
        out["error"] = f"{type(exc).__name__}: {exc}"[:500]
    print("@@CHK " + json.dumps(out), flush=True)
    return 0 if out.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
