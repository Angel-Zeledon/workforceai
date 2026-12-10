"""Load a model package on the agent and score rows: one wrapper over every flavor.

Runs on the compute agent (the user's machine), which is where model files may be
deserialised. Framework libraries are imported only for the flavor in use, so an
agent without, say, TensorFlow still serves scikit-learn models.

``load(folder, manifest, gpu)`` returns an object with ``predict(frame) -> list``.

The file is self-contained (standard library + the framework + pandas): the agent
copies it next to a package and runs it with the package's own environment as a
worker (``python package_loader.py <folder> <manifest.json> <gpu>``) that reads one
JSON line ``{"rows": [...]}`` per request on stdin and answers one JSON line.
"""

from __future__ import annotations

import importlib
import json
import posixpath
import sys
from pathlib import Path
from typing import Any


def _safe_rel(path: str) -> str | None:
    """A relative path that stays inside the package (POSIX form), else None."""
    p = str(path).replace("\\", "/")
    if not p or p.startswith("/") or (len(p) > 1 and p[1] == ":"):
        return None
    norm = posixpath.normpath(p)
    if norm in (".", "") or norm.startswith("../") or norm == "..":
        return None
    return norm


class PackageModel:
    """The generic python-function interface every flavor is wrapped in."""

    def __init__(self, flavor: str, model: Any, manifest: dict[str, Any], gpu: bool) -> None:
        self.flavor, self.model, self.manifest, self.gpu = flavor, model, manifest, gpu

    # -- input --------------------------------------------------------
    def _columns(self, frame: Any) -> Any:
        sig = (self.manifest.get("signature") or {}).get("inputs") or []
        names = [c["name"] for c in sig if isinstance(c, dict) and c.get("name") in frame.columns]
        return frame[names] if names and len(names) == len(sig) else frame

    def _array(self, frame: Any) -> Any:
        import numpy as np

        return np.asarray(self._columns(frame).to_numpy(), dtype=np.float32)

    # -- predict ------------------------------------------------------
    def predict(self, frame: Any) -> list[Any]:
        f = self.flavor
        if f in ("sklearn", "lightgbm", "catboost", "python_function"):
            out = self.model.predict(self._columns(frame))
        elif f == "xgboost":
            import xgboost as xgb

            if isinstance(self.model, xgb.Booster):
                out = self.model.predict(xgb.DMatrix(self._columns(frame)))
            else:
                out = self.model.predict(self._columns(frame))
        elif f == "onnx":
            sess = self.model
            first = sess.get_inputs()[0]
            if len(sess.get_inputs()) == 1:
                feeds = {first.name: self._array(frame)}
            else:
                import numpy as np

                feeds = {i.name: np.asarray(frame[i.name].to_numpy(), dtype=np.float32).reshape(-1, 1)
                         for i in sess.get_inputs()}
            out = sess.run(None, feeds)[0]
        elif f == "pytorch":
            import torch

            device = "cuda" if self.gpu and torch.cuda.is_available() else "cpu"
            with torch.no_grad():
                out = self.model(torch.from_numpy(self._array(frame)).to(device)).detach().cpu().numpy()
        elif f == "tensorflow":
            out = self.model.predict(self._array(frame), verbose=0)
        elif f == "transformers":
            col = next((c for c in ("text", "inputs", "input") if c in frame.columns), frame.columns[0])
            out = self.model([str(v) for v in frame[col].tolist()])
        else:
            raise RuntimeError(f"unsupported flavor {f!r}")
        return _plain(out)


def _plain(out: Any) -> list[Any]:
    """JSON-friendly predictions: numpy arrays / scalars become lists and numbers."""
    tolist = getattr(out, "tolist", None)
    if callable(tolist):
        out = tolist()
    if isinstance(out, tuple):
        out = list(out)
    if not isinstance(out, list):
        out = [out]
    return out


def _import(ref: str, root: Path) -> Any:
    mod, _, attr = ref.partition(":")
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))
    return getattr(importlib.import_module(mod), attr)


def _first(root: Path, files: list[str]) -> Path:
    for f in files:
        p = root / f
        if p.exists():
            return p
    raise FileNotFoundError("the package's model file is missing")


def load(root: Path, manifest: dict[str, Any], gpu: bool = False) -> PackageModel:
    """Deserialise the package in ``root`` according to its manifest."""
    flavor = str(manifest.get("flavor"))
    files = [str(f) for f in manifest.get("files") or []]
    opts = manifest.get("options") or {}
    named = opts.get("model_file") or opts.get("model_dir")
    if isinstance(named, str) and named:
        rel = _safe_rel(named)
        if rel is None:
            raise RuntimeError("the package names a model file outside itself")
        path = root / rel
    else:
        path = _first(root, files) if files and flavor != "python_function" else root
    pickled = path.suffix in (".pkl", ".pickle", ".joblib", ".jl") or opts.get("serialization") in ("joblib", "pickle")
    if flavor == "sklearn" or (pickled and flavor in ("xgboost", "lightgbm", "catboost")):
        if opts.get("serialization") == "joblib" or path.suffix in (".joblib", ".jl"):
            import joblib

            model = joblib.load(path)
        else:
            import pickle

            with open(path, "rb") as fh:
                model = pickle.load(fh)  # noqa: S301 - the user's own model, on the user's machine
    elif flavor == "xgboost":
        import xgboost as xgb

        model = xgb.Booster()
        model.load_model(str(path))
    elif flavor == "lightgbm":
        import lightgbm as lgb

        model = lgb.Booster(model_file=str(path))
    elif flavor == "catboost":
        from catboost import CatBoost

        model = CatBoost()
        model.load_model(str(path))
    elif flavor == "onnx":
        import onnxruntime as ort

        providers = ["CUDAExecutionProvider", "CPUExecutionProvider"] if gpu else ["CPUExecutionProvider"]
        avail = set(ort.get_available_providers())
        model = ort.InferenceSession(str(path), providers=[p for p in providers if p in avail] or None)
    elif flavor == "pytorch":
        import torch

        device = "cuda" if gpu and torch.cuda.is_available() else "cpu"
        if opts.get("mode", "torchscript") == "torchscript":
            model = torch.jit.load(str(path), map_location=device)
        else:
            cls = _import(str(opts.get("module")), root)
            model = cls(**(opts.get("init_kwargs") or {}))
            state = torch.load(str(path), map_location=device, weights_only=True)
            model.load_state_dict(state)
            model.to(device)
        model.eval()
    elif flavor == "tensorflow":
        import tensorflow as tf

        model = tf.keras.models.load_model(str(path))
    elif flavor == "transformers":
        from transformers import pipeline

        model = pipeline(task=opts.get("task") or None, model=str(path), device=0 if gpu else -1)
    elif flavor == "python_function":
        cls = _import(str(manifest.get("python_function") or opts.get("python_function")), root)
        model = cls()
        load_context = getattr(model, "load_context", None)
        if callable(load_context):
            load_context(str(root))
    else:
        raise RuntimeError(f"unsupported flavor {flavor!r}")
    return PackageModel(flavor, model, manifest, gpu)


__all__ = ["PackageModel", "load"]


def _json_default(o: Any) -> Any:
    item = getattr(o, "item", None)
    if callable(item):
        return item()
    tolist = getattr(o, "tolist", None)
    if callable(tolist):
        return tolist()
    return str(o)


def _stdio_main(argv: list[str]) -> int:
    """Worker mode: load once, then answer ``{"rows": [...]}`` lines until stdin closes."""
    folder, manifest_path, gpu = Path(argv[0]), Path(argv[1]), argv[2] == "1"
    out = sys.stdout
    try:
        import pandas as pd

        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        model = load(folder, manifest, gpu)
    except Exception as exc:  # noqa: BLE001
        out.write(json.dumps({"ready": False, "error": f"{type(exc).__name__}: {exc}"[:500]}) + "\n")
        out.flush()
        return 1
    out.write(json.dumps({"ready": True}) + "\n")
    out.flush()
    for line in sys.stdin:
        if not line.strip():
            continue
        try:
            rows = json.loads(line).get("rows") or []
            answer: dict[str, Any] = {"predictions": model.predict(pd.DataFrame.from_records(rows))}
        except Exception as exc:  # noqa: BLE001 - one bad request never stops the worker
            answer = {"error": f"{type(exc).__name__}: {exc}"[:500]}
        out.write(json.dumps(answer, default=_json_default) + "\n")
        out.flush()
    return 0


if __name__ == "__main__":
    sys.exit(_stdio_main(sys.argv[1:]))
