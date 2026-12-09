"""Model flavors, signatures, input examples and serialisation for ``log_model``.

Every library is touched lazily and only through duck typing on the object the
caller hands in, so none of them is imported unless the model came from it.
Files written here are only ever stored by the server: it never unpickles them.
"""

from __future__ import annotations

import json
import math
import warnings
from pathlib import Path
from typing import Any

from mlflow_es.errors import ConfigurationError

MAX_INPUT_EXAMPLE_BYTES = 64 * 1024
EXAMPLE_ROWS = 5

#: Top-level package of a class in the model's MRO -> flavor. The first class of
#: the MRO that matches wins, so an XGBClassifier is ``xgboost``, not ``sklearn``.
_ROOTS = {
    "xgboost": "xgboost",
    "lightgbm": "lightgbm",
    "catboost": "catboost",
    "transformers": "transformers",
    "lightning": "torch",
    "pytorch_lightning": "torch",
    "torch": "torch",
    "keras": "keras",
    "tensorflow": "keras",
    "onnx": "onnx",
    "sklearn": "sklearn",
}

FLAVORS = ("sklearn", "xgboost", "lightgbm", "catboost", "torch", "keras", "transformers", "onnx", "custom")


def detect_flavor(model: Any) -> str:
    """Name the flavor of ``model`` from the packages its classes come from."""
    if isinstance(model, (bytes, bytearray)):
        return "onnx"
    for cls in type(model).__mro__:
        root = (cls.__module__ or "").split(".")[0]
        if root in _ROOTS:
            return _ROOTS[root]
    return "custom"


# ---------------------------------------------------------------- json helpers


def plain_number(value: Any) -> Any:
    """A numpy / pandas scalar as a plain Python number (NaN and inf become None)."""
    if hasattr(value, "item") and not isinstance(value, (str, bytes)):
        try:
            value = value.item()
        except (ValueError, TypeError):
            pass
    if isinstance(value, float) and not math.isfinite(value):
        return None
    return value


def to_list(value: Any) -> list[Any]:
    if hasattr(value, "tolist"):
        return value.tolist()
    return [list(r) for r in value]


def json_safe(value: Any) -> Any:
    """Recursively turn ``value`` into something ``json.dumps`` accepts."""
    if value is None or isinstance(value, (bool, str)):
        return value
    if isinstance(value, (int, float)):
        return plain_number(value)
    if isinstance(value, dict):
        return {str(k): json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [json_safe(v) for v in value]
    if hasattr(value, "tolist"):
        return json_safe(value.tolist())
    if hasattr(value, "item"):
        return json_safe(value.item())
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return str(value)


# -------------------------------------------------------------------- signature


def _dtype_name(dtype: Any) -> str:
    text = str(dtype)
    kind = getattr(dtype, "kind", "")
    if kind == "O" or text in ("object", "string", "str"):
        return "string"
    if kind == "b" or text == "bool":
        return "boolean"
    if kind == "M" or text.startswith("datetime"):
        return "datetime"
    if text == "category":
        return "category"
    return text


def _is_frame(x: Any) -> bool:
    return hasattr(x, "columns") and hasattr(x, "dtypes") and hasattr(x, "head")


def _is_array(x: Any) -> bool:
    return hasattr(x, "shape") and hasattr(x, "dtype") and hasattr(x, "tolist") and not _is_frame(x)


def _spec(x: Any, default_name: str) -> list[dict[str, Any]]:
    if _is_frame(x):
        return [{"name": str(c), "type": _dtype_name(t)} for c, t in zip(x.columns, x.dtypes)]
    if hasattr(x, "dtype") and hasattr(x, "name") and hasattr(x, "tolist") and not hasattr(x, "shape"):
        return [{"name": str(x.name or default_name), "type": _dtype_name(x.dtype)}]
    if _is_array(x):
        shape = [-1, *[int(s) for s in x.shape[1:]]]
        if x.ndim == 1 or hasattr(x, "name"):
            return [{"name": str(getattr(x, "name", None) or default_name), "type": _dtype_name(x.dtype)}]
        return [
            {"name": default_name, "type": "tensor", "dtype": _dtype_name(x.dtype), "shape": shape}
        ]
    if isinstance(x, dict):
        return [{"name": str(k), "type": _dtype_name(getattr(v, "dtype", type(v).__name__))} for k, v in x.items()]
    if isinstance(x, (list, tuple)) and x:
        return [{"name": default_name, "type": type(x[0]).__name__}]
    return [{"name": default_name, "type": type(x).__name__}]


def infer_signature(model_input: Any, model_output: Any = None) -> dict[str, Any]:
    """``{"inputs": [{name, type}], "outputs": [...]}`` from sample data.

    Pandas gives one entry per column (name + dtype); numpy arrays give one
    ``tensor`` entry with a ``shape`` whose first dimension is ``-1``.
    """
    sig: dict[str, Any] = {"inputs": _spec(model_input, "input")}
    sig["outputs"] = _spec(model_output, "output") if model_output is not None else []
    return sig


# ---------------------------------------------------------------- input example


def make_input_example(example: Any, *, rows: int = EXAMPLE_ROWS) -> dict[str, Any] | None:
    """A JSON-serialisable example of at most 64 KB (rows are dropped until it fits).

    Returns ``None`` (with a warning) when even one row is too large.
    """
    if _is_frame(example):
        head = example.head(rows)
        payload: dict[str, Any] = {
            "columns": [str(c) for c in head.columns],
            "data": json_safe(head.values.tolist()),
        }
        data_key = "data"
    elif _is_array(example):
        payload = {"data": json_safe(example[:rows].tolist())}
        data_key = "data"
    elif isinstance(example, dict):
        payload = {"data": json_safe(example)}
        data_key = None
    elif isinstance(example, (list, tuple)):
        payload = {"data": json_safe(list(example)[:rows])}
        data_key = "data"
    else:
        payload = {"data": json_safe(example)}
        data_key = None
    while True:
        size = len(json.dumps(payload).encode("utf-8"))
        if size <= MAX_INPUT_EXAMPLE_BYTES:
            return payload
        data = payload.get(data_key) if data_key else None
        if isinstance(data, list) and len(data) > 1:
            payload[data_key] = data[: max(1, len(data) // 2)]
            continue
        warnings.warn("input_example is larger than 64 KB even with one row; it was dropped", stacklevel=3)
        return None


# ---------------------------------------------------------------- serialisation


def _dump_pickle(model: Any, dest: Path) -> Path:
    """joblib when importable, else pickle (documented: stored, never loaded by the server)."""
    try:
        import joblib

        path = dest / "model.joblib"
        joblib.dump(model, path)
    except ImportError:
        import pickle

        path = dest / "model.pkl"
        with path.open("wb") as fh:
            pickle.dump(model, fh)
    return path


def _walk(root: Path, prefix: str) -> list[tuple[str, Path]]:
    out = []
    for p in sorted(root.rglob("*")):
        if p.is_file():
            out.append((f"{prefix}/{p.relative_to(root).as_posix()}", p))
    return out


def serialize(model: Any, flavor: str, workdir: Path) -> list[tuple[str, Path]]:
    """Write ``model`` into ``workdir``; returns ``[(relative path on the server, local file)]``."""
    if flavor not in FLAVORS:
        raise ConfigurationError(f"unknown flavor {flavor!r}; use one of {', '.join(FLAVORS)}")
    meta = {"flavor": flavor, "python_class": f"{type(model).__module__}.{type(model).__qualname__}"}
    files: list[tuple[str, Path]]
    if flavor == "xgboost":
        path = workdir / "model.json"
        model.save_model(str(path))
        files = [("model.json", path)]
    elif flavor == "lightgbm":
        booster = getattr(model, "booster_", model)
        path = workdir / "model.txt"
        path.write_text(booster.model_to_string(), encoding="utf-8")
        files = [("model.txt", path)]
    elif flavor == "catboost":
        path = workdir / "model.cbm"
        model.save_model(str(path), format="cbm")
        files = [("model.cbm", path)]
    elif flavor == "keras":
        path = workdir / "model.keras"
        model.save(str(path))
        files = [("model.keras", path)]
    elif flavor == "torch":
        import torch

        path = workdir / ("state_dict.pt" if hasattr(model, "state_dict") else "model.pt")
        torch.save(model.state_dict() if hasattr(model, "state_dict") else model, path)
        files = [(path.name, path)]
    elif flavor == "transformers":
        target = workdir / "model"
        target.mkdir()
        model.save_pretrained(str(target))
        files = _walk(target, "model")
    elif flavor == "onnx":
        path = workdir / "model.onnx"
        raw = bytes(model) if isinstance(model, (bytes, bytearray)) else model.SerializeToString()
        path.write_bytes(raw)
        files = [("model.onnx", path)]
    else:  # sklearn and custom: the library has no stable text format
        dumped = _dump_pickle(model, workdir)
        files = [(dumped.name, dumped)]
    info = workdir / "model_info.json"
    meta["files"] = [name for name, _ in files]
    info.write_text(json.dumps(meta, indent=2), encoding="utf-8")
    return [*files, ("model_info.json", info)]
