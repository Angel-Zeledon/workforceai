"""Probe: what the pytest image has for the vision tests (removed before the end)."""


def test_probe():
    import importlib
    import os

    out = {}
    for m in ("onnx", "onnxruntime", "PIL", "numpy", "sklearn", "lightgbm"):
        try:
            mod = importlib.import_module(m)
            out[m] = getattr(mod, "__version__", "?")
        except Exception as exc:  # noqa: BLE001
            out[m] = f"MISSING {type(exc).__name__}"
    out["cpus"] = os.cpu_count()
    assert False, f"PROBE {out}"
