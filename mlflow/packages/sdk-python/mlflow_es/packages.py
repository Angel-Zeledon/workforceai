"""Write models in the mymlflow package format, from any framework.

A package is a folder holding ``mymlflow-package.json`` (the manifest) next to
the model files. Write one into ``$MLFLOW_OUTPUT_DIR`` at the end of a
training job and the platform registers it; or import a folder you wrote
anywhere else with ``client.model_packages.import_file``.

Nothing here imports a machine-learning library when the module loads: each
flavor imports its framework inside :func:`save_package` only when asked to
write that flavor, so this client keeps a single runtime dependency.

Manifest (``format: "mymlflow-package/1"``)::

    {
      "format": "mymlflow-package/1",
      "flavor": "sklearn",
      "framework": "scikit-learn",
      "framework_version": "1.6.1",
      "files": ["model.joblib"],
      "options": {"model_file": "model.joblib", "serialization": "joblib"},
      "signature": {"inputs": [{"name": "age", "type": "long"}],
                    "outputs": [{"name": "prediction", "type": "long"}]},
      "input_example": [{"age": 42}],
      "requirements": ["scikit-learn==1.6.1"],
      "gpu": false
    }

Flavor options written per flavor (all under ``options``):

=================  ==========================================================
sklearn            ``model_file``, ``serialization`` (``joblib`` | ``pickle``)
xgboost            ``model_file`` (``model.json``)
lightgbm           ``model_file`` (``model.txt``)
catboost           ``model_file`` (``model.cbm``)
pytorch            ``mode`` ``torchscript`` + ``model_file`` (``model.pt``), or
                   ``mode`` ``state_dict`` + ``model_file`` (``state_dict.pt``)
                   + ``module`` (``"pkg.mod:Class"``) + ``init_kwargs``
tensorflow         ``serialization`` ``keras`` + ``model_file``
                   (``model.keras``), or ``saved_model`` + ``model_dir``
transformers       ``model_dir`` (``pipeline``) + ``task``
onnx               ``model_file`` (``model.onnx``)
python_function    top-level ``python_function``: ``"module:Class"`` whose
                   class has ``load(path)`` and ``predict(df)``
=================  ==========================================================
"""

from __future__ import annotations

import datetime as _dt
import json
import math
import os
import re
import shutil
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

FORMAT = "mymlflow-package/1"
MANIFEST_NAME = "mymlflow-package.json"

FLAVORS: tuple[str, ...] = (
    "sklearn",
    "xgboost",
    "lightgbm",
    "catboost",
    "pytorch",
    "tensorflow",
    "transformers",
    "onnx",
    "python_function",
)
SIGNATURE_TYPES = frozenset(
    {"double", "float", "long", "integer", "boolean", "string", "binary", "datetime", "tensor"}
)
#: Name of the library each flavor needs where the model is served (pip name).
FRAMEWORKS: dict[str, str] = {
    "sklearn": "scikit-learn",
    "xgboost": "xgboost",
    "lightgbm": "lightgbm",
    "catboost": "catboost",
    "pytorch": "torch",
    "tensorflow": "tensorflow",
    "transformers": "transformers",
    "onnx": "onnxruntime",
    "python_function": "python",
}
#: Import name of each framework, to read its version.
_IMPORT_NAMES: dict[str, str] = {
    "sklearn": "sklearn",
    "xgboost": "xgboost",
    "lightgbm": "lightgbm",
    "catboost": "catboost",
    "pytorch": "torch",
    "tensorflow": "tensorflow",
    "transformers": "transformers",
}

#: Limits the server enforces on a manifest (checked here first).
MAX_FILES = 5000
MAX_SIGNATURE_ITEMS = 64
MAX_SHAPE_DIMS = 8
MAX_REQUIREMENTS = 200
MAX_INPUT_EXAMPLE_CHARS = 32_768
MAX_OPTIONS = 40
MAX_OPTION_JSON_CHARS = 16_384

_MODULE_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_.]{0,200}:[A-Za-z_][A-Za-z0-9_]{0,100}$")
_EXAMPLE_ROWS = 5


class PackageError(ValueError):
    """A package or manifest that the platform would refuse."""


# ---------------------------------------------------------------- validation


def safe_relpath(path: Any) -> str | None:
    """``path`` as a clean relative POSIX path, or ``None`` if it escapes the package."""
    if not isinstance(path, str) or not path or len(path) > 512:
        return None
    p = path.replace("\\", "/")
    if p.startswith("/") or re.match(r"^[A-Za-z]:", p):
        return None
    parts = [x for x in p.split("/") if x not in ("", ".")]
    if not parts or any(x == ".." for x in parts):
        return None
    if any(not ch.isprintable() for ch in p):
        return None
    return "/".join(parts)


def _check_items(items: Any, what: str) -> None:
    if not isinstance(items, list) or len(items) > MAX_SIGNATURE_ITEMS:
        raise PackageError(f"signature {what} must be a list of at most {MAX_SIGNATURE_ITEMS} items")
    for item in items:
        if not isinstance(item, Mapping):
            raise PackageError(f"each signature {what} item must be an object")
        name = item.get("name")
        if not isinstance(name, str) or not name or len(name) > 128:
            raise PackageError(f"each signature {what} item needs a name (1 to 128 characters)")
        if item.get("type") not in SIGNATURE_TYPES:
            raise PackageError(
                f"signature type of {name!r} must be one of {sorted(SIGNATURE_TYPES)}"
            )
        shape = item.get("shape")
        if shape is not None and (
            not isinstance(shape, list)
            or len(shape) > MAX_SHAPE_DIMS
            or not all(isinstance(d, int) and not isinstance(d, bool) and d >= -1 for d in shape)
        ):
            raise PackageError(f"shape of {name!r} must be a list of integers (-1 = any size)")


def validate_signature(signature: Any) -> None:
    """Raise :class:`PackageError` unless ``signature`` is ``None`` or ``{inputs, outputs}``."""
    if signature is None:
        return
    if not isinstance(signature, Mapping):
        raise PackageError("signature must be an object with inputs and outputs")
    _check_items(signature.get("inputs") or [], "inputs")
    _check_items(signature.get("outputs") or [], "outputs")


def validate_manifest(manifest: Any, root: str | os.PathLike[str] | None = None) -> None:
    """Apply the rules the server applies to a manifest; raise :class:`PackageError`.

    With ``root`` (the package folder) every listed file must also exist.
    """
    if not isinstance(manifest, Mapping):
        raise PackageError("the manifest must be a JSON object")
    if manifest.get("format") != FORMAT:
        raise PackageError(f"format must be {FORMAT!r}")
    flavor = manifest.get("flavor")
    if flavor not in FLAVORS:
        raise PackageError(f"flavor must be one of {list(FLAVORS)}")
    files = manifest.get("files")
    if not isinstance(files, list) or not files or len(files) > MAX_FILES:
        raise PackageError(f"files must list the model files (1 to {MAX_FILES})")
    for f in files:
        rel = safe_relpath(f)
        if rel is None:
            raise PackageError(f"file path {f!r} must be relative and stay inside the package")
        if root is not None and not (Path(root) / rel).exists():
            raise PackageError(f"{rel} is listed in the manifest but missing from the package")
    validate_signature(manifest.get("signature"))
    options = manifest.get("options") or {}
    if not isinstance(options, Mapping):
        raise PackageError("options must be an object")
    if len(options) > MAX_OPTIONS:
        raise PackageError(f"options may hold at most {MAX_OPTIONS} keys")
    for key, value in options.items():
        if isinstance(value, Mapping | list) and len(json.dumps(value, default=str)) > MAX_OPTION_JSON_CHARS:
            raise PackageError(f"option {key!r} is too large")
    if flavor == "python_function":
        entry = manifest.get("python_function") or options.get("python_function")
        if not isinstance(entry, str) or not _MODULE_RE.match(entry):
            raise PackageError("python_function must be 'module:Class'")
    if flavor == "pytorch":
        mode = options.get("mode", "torchscript")
        if mode not in ("torchscript", "state_dict"):
            raise PackageError("pytorch mode must be 'torchscript' or 'state_dict'")
        if mode == "state_dict":
            module = options.get("module")
            if not isinstance(module, str) or not _MODULE_RE.match(module):
                raise PackageError("a pytorch state_dict package needs options.module 'module:Class'")
    reqs = manifest.get("requirements")
    if reqs is not None and (
        not isinstance(reqs, list)
        or len(reqs) > MAX_REQUIREMENTS
        or not all(isinstance(r, str) for r in reqs)
    ):
        raise PackageError(f"requirements must be a list of at most {MAX_REQUIREMENTS} strings")
    example = manifest.get("input_example")
    if example is not None and len(json.dumps(example, default=str)) > MAX_INPUT_EXAMPLE_CHARS:
        raise PackageError(f"input_example is larger than {MAX_INPUT_EXAMPLE_CHARS} characters of JSON")


def read_manifest(path: str | os.PathLike[str], *, check_files: bool = True) -> dict[str, Any]:
    """Load and validate a manifest (``path`` = the package folder or the JSON file)."""
    p = Path(path)
    file = p / MANIFEST_NAME if p.is_dir() else p
    if not file.is_file():
        raise PackageError(f"no {MANIFEST_NAME} in {p}")
    try:
        manifest = json.loads(file.read_text(encoding="utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise PackageError(f"{file} is not valid JSON: {exc}") from exc
    validate_manifest(manifest, file.parent if check_files else None)
    return manifest


# ---------------------------------------------------------------- signatures


def _dtype_type(kind: str, itemsize: int) -> str:
    """Signature type of a NumPy dtype ``kind`` / ``itemsize``."""
    if kind == "b":
        return "boolean"
    if kind in ("i", "u"):
        return "long" if itemsize >= 8 or (kind == "u" and itemsize >= 4) else "integer"
    if kind == "f":
        return "float" if itemsize <= 4 else "double"
    if kind == "M":
        return "datetime"
    if kind == "S":
        return "binary"
    return "string"


def _value_type(value: Any) -> str:
    """Signature type of one Python value."""
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, int):
        return "long"
    if isinstance(value, float):
        return "double"
    if isinstance(value, bytes | bytearray):
        return "binary"
    if isinstance(value, _dt.datetime | _dt.date):
        return "datetime"
    kind = getattr(getattr(value, "dtype", None), "kind", None)
    if kind is not None:  # a NumPy scalar
        return _dtype_type(kind, int(getattr(value.dtype, "itemsize", 8)))
    return "string"


def _first_present(values: Any) -> Any:
    for v in values:
        if v is None:
            continue
        if isinstance(v, float) and math.isnan(v):
            continue
        return v
    return None


def _columns_of_frame(frame: Any) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for name in frame.columns:
        dtype = frame[name].dtype
        kind = getattr(dtype, "kind", "O")
        if kind == "O":
            sample = _first_present(frame[name].head(100).tolist())
            typ = _value_type(sample) if sample is not None else "string"
        else:
            typ = _dtype_type(kind, int(getattr(dtype, "itemsize", 8)))
        out.append({"name": str(name), "type": typ})
    return out


def _describe(data: Any, default_name: str) -> list[dict[str, Any]]:
    """Signature items of a DataFrame, Series, array, dict of arrays, records or list."""
    if data is None:
        return []
    if hasattr(data, "columns") and hasattr(data, "dtypes"):  # DataFrame
        return _columns_of_frame(data)
    if hasattr(data, "dtype") and hasattr(data, "shape"):  # Series or ndarray
        shape = list(getattr(data, "shape", ()) or ())
        name = getattr(data, "name", None) if hasattr(data, "index") else None
        kind = getattr(data.dtype, "kind", "O")
        if len(shape) <= 1:
            if kind == "O":
                sample = _first_present(list(data[:100]))
                typ = _value_type(sample) if sample is not None else "string"
            else:
                typ = _dtype_type(kind, int(getattr(data.dtype, "itemsize", 8)))
            return [{"name": str(name if name is not None else default_name), "type": typ}]
        return [{"name": default_name, "type": "tensor", "shape": [-1, *[int(d) for d in shape[1:]]]}]
    if isinstance(data, Mapping):  # several named tensors or one record
        items: list[dict[str, Any]] = []
        for key, value in data.items():
            if hasattr(value, "shape") and len(getattr(value, "shape", ())) > 1:
                dims = [int(d) for d in value.shape[1:]]
                items.append({"name": str(key), "type": "tensor", "shape": [-1, *dims]})
            elif hasattr(value, "dtype") and hasattr(value, "shape"):
                items.extend({**i, "name": str(key)} for i in _describe(value, str(key)))
            elif isinstance(value, list | tuple):
                sample = _first_present(value)
                items.append({"name": str(key), "type": _value_type(sample) if sample is not None else "string"})
            else:
                items.append({"name": str(key), "type": _value_type(value)})
        return items
    if isinstance(data, list | tuple):
        if not data:
            return []
        first = data[0]
        if isinstance(first, Mapping):  # records
            keys: dict[str, Any] = {}
            for row in data[:100]:
                for k, v in row.items():
                    if keys.get(k) is None:
                        keys[k] = v
            return [
                {"name": str(k), "type": _value_type(v) if v is not None else "string"}
                for k, v in keys.items()
            ]
        if isinstance(first, list | tuple):
            return [{"name": default_name, "type": "tensor", "shape": [-1, len(first)]}]
        sample = _first_present(data)
        return [{"name": default_name, "type": _value_type(sample) if sample is not None else "string"}]
    return [{"name": default_name, "type": _value_type(data)}]


def infer_signature(data: Any, predictions: Any = None) -> dict[str, Any]:
    """Describe a model's inputs (and outputs) from example data.

    ``data`` and ``predictions`` may be a pandas DataFrame or Series, a NumPy
    array, a dict of arrays, a list of row dicts, or a plain list. Columns
    become ``{name, type}``; arrays with more than one dimension become
    ``{name, type: "tensor", shape: [-1, ...]}``. Neither pandas nor NumPy is
    imported here: the objects are read through their own attributes.
    """
    signature = {
        "inputs": _describe(data, "input"),
        "outputs": _describe(predictions, "prediction"),
    }
    validate_signature(signature)
    return signature


# ---------------------------------------------------------------- writer


def _example(value: Any) -> Any:
    """A small JSON-ready input example (first rows only)."""
    if value is None:
        return None
    if hasattr(value, "to_dict") and hasattr(value, "columns"):  # DataFrame
        frame = value.head(_EXAMPLE_ROWS)
        return json.loads(frame.to_json(orient="records", date_format="iso"))
    if hasattr(value, "tolist"):  # ndarray / Series
        rows = value.tolist()
        return rows[:_EXAMPLE_ROWS] if isinstance(rows, list) else rows
    if isinstance(value, list | tuple):
        return json.loads(json.dumps(list(value[:_EXAMPLE_ROWS]), default=str))
    return json.loads(json.dumps(value, default=str))


def _requirements(value: Any) -> list[str] | None:
    if value is None:
        return None
    looks_like_path = isinstance(value, os.PathLike) or (
        isinstance(value, str) and "\n" not in value and value.endswith(".txt")
    )
    if looks_like_path and Path(value).is_file():
        value = Path(value).read_text(encoding="utf-8")
    if isinstance(value, str):
        lines = [ln.split("#", 1)[0].strip() for ln in value.splitlines()]
        return [ln for ln in lines if ln]
    return [str(r) for r in value]


def _framework_version(flavor: str) -> str | None:
    name = _IMPORT_NAMES.get(flavor)
    if name is None:
        return None
    try:
        module = __import__(name)
    except Exception:  # noqa: BLE001 - the version is informative only
        return None
    version = getattr(module, "__version__", None)
    return str(version) if version else None


def _copy_files(files: Any, dest: Path) -> list[str]:
    """Copy extra files or folders into the package; returns their relative paths."""
    if files is None:
        return []
    pairs: list[tuple[str, Path]] = []
    if isinstance(files, Mapping):
        pairs = [(str(k), Path(v)) for k, v in files.items()]
    elif isinstance(files, str | os.PathLike):
        pairs = [(Path(files).name, Path(files))]
    else:
        pairs = [(Path(f).name, Path(f)) for f in files]
    out: list[str] = []
    for rel, src in pairs:
        clean = safe_relpath(rel)
        if clean is None or clean == MANIFEST_NAME:
            raise PackageError(f"cannot place a file at {rel!r} inside the package")
        target = dest / clean
        if src.is_dir():
            shutil.copytree(src, target, dirs_exist_ok=True)
        elif src.is_file():
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, target)
        else:
            raise PackageError(f"no such file or folder: {src}")
        out.append(clean)
    return out


def _module_of(model: Any) -> str | None:
    cls = type(model)
    module = getattr(cls, "__module__", "")
    qual = getattr(cls, "__qualname__", "")
    if not module or module == "__main__" or "." in qual or "<" in qual:
        return None
    entry = f"{module}:{qual}"
    return entry if _MODULE_RE.match(entry) else None


def _json_ready(value: Any, what: str) -> Any:
    try:
        return json.loads(json.dumps(value))
    except (TypeError, ValueError) as exc:
        raise PackageError(f"{what} must be JSON (numbers, strings, lists, objects)") from exc


def _write_sklearn(model: Any, dest: Path, opts: dict[str, Any]) -> tuple[list[str], dict[str, Any]]:
    serialization = opts.pop("serialization", None)
    if serialization not in (None, "joblib", "pickle"):
        raise PackageError("serialization must be 'joblib' or 'pickle'")
    if serialization in (None, "joblib"):
        try:
            import joblib
        except ImportError:
            if serialization == "joblib":
                raise
            joblib = None  # type: ignore[assignment]
        if joblib is not None:
            joblib.dump(model, dest / "model.joblib")
            return ["model.joblib"], {"model_file": "model.joblib", "serialization": "joblib"}
    import pickle

    with open(dest / "model.pkl", "wb") as fh:
        pickle.dump(model, fh, protocol=4)
    return ["model.pkl"], {"model_file": "model.pkl", "serialization": "pickle"}


def _write_booster(
    flavor: str, model: Any, dest: Path, opts: dict[str, Any]
) -> tuple[list[str], dict[str, Any]]:
    name = {"xgboost": "model.json", "lightgbm": "model.txt", "catboost": "model.cbm"}[flavor]
    target = model
    if flavor == "lightgbm" and hasattr(model, "booster_"):
        target = model.booster_  # the scikit-learn wrapper keeps the Booster here
    if not hasattr(target, "save_model"):
        raise PackageError(f"a {flavor} model needs a save_model method")
    target.save_model(str(dest / name))
    return [name], {"model_file": name}


def _write_pytorch(model: Any, dest: Path, opts: dict[str, Any]) -> tuple[list[str], dict[str, Any]]:
    import torch

    scripted = isinstance(model, torch.jit.ScriptModule)
    if opts.pop("torchscript", False) or scripted:
        if not scripted:
            model = torch.jit.script(model)
        torch.jit.save(model, str(dest / "model.pt"))
        return ["model.pt"], {"mode": "torchscript", "model_file": "model.pt"}
    module = opts.pop("module", None) or _module_of(model)
    if not isinstance(module, str) or not _MODULE_RE.match(module):
        raise PackageError(
            "a state_dict package needs module='pkg.mod:Class' (the class to rebuild the "
            "network from), or pass torchscript=True"
        )
    init_kwargs = _json_ready(opts.pop("init_kwargs", None) or {}, "init_kwargs")
    state = model.state_dict() if hasattr(model, "state_dict") else model
    torch.save(state, str(dest / "state_dict.pt"))
    return ["state_dict.pt"], {
        "mode": "state_dict",
        "model_file": "state_dict.pt",
        "module": module,
        "init_kwargs": init_kwargs,
    }


def _write_tensorflow(model: Any, dest: Path, opts: dict[str, Any]) -> tuple[list[str], dict[str, Any]]:
    serialization = opts.pop("serialization", None) or opts.pop("format", None)
    if serialization is None:
        serialization = "keras" if hasattr(model, "save") and hasattr(model, "layers") else "saved_model"
    if serialization == "keras":
        model.save(str(dest / "model.keras"))
        return ["model.keras"], {"serialization": "keras", "model_file": "model.keras"}
    if serialization == "saved_model":
        import tensorflow as tf

        tf.saved_model.save(model, str(dest / "saved_model"))
        return ["saved_model"], {"serialization": "saved_model", "model_dir": "saved_model"}
    raise PackageError("serialization must be 'keras' or 'saved_model'")


def _write_transformers(model: Any, dest: Path, opts: dict[str, Any]) -> tuple[list[str], dict[str, Any]]:
    task = opts.pop("task", None) or getattr(model, "task", None)
    if not isinstance(task, str) or not task:
        raise PackageError("a transformers package needs task= (e.g. 'text-classification')")
    if not hasattr(model, "save_pretrained"):
        raise PackageError("pass a transformers pipeline (it has save_pretrained)")
    model.save_pretrained(str(dest / "pipeline"))
    return ["pipeline"], {"model_dir": "pipeline", "task": task}


def _write_onnx(model: Any, dest: Path, opts: dict[str, Any]) -> tuple[list[str], dict[str, Any]]:
    if isinstance(model, bytes | bytearray | memoryview):
        data = bytes(model)
    elif isinstance(model, str | os.PathLike):
        data = Path(model).read_bytes()
    elif hasattr(model, "SerializeToString"):
        data = model.SerializeToString()
    else:
        raise PackageError("an onnx model must be bytes, a .onnx path or an onnx ModelProto")
    if not data:
        raise PackageError("the onnx model is empty")
    (dest / "model.onnx").write_bytes(data)
    return ["model.onnx"], {"model_file": "model.onnx"}


def save_package(
    path: str | os.PathLike[str],
    *,
    flavor: str,
    model: Any = None,
    files: Sequence[str | os.PathLike[str]] | Mapping[str, str | os.PathLike[str]] | None = None,
    signature: Mapping[str, Any] | None = None,
    input_example: Any = None,
    gpu: bool = False,
    requirements: Sequence[str] | str | None = None,
    python_function: str | None = None,
    overwrite: bool = False,
    **flavor_options: Any,
) -> Path:
    """Write ``model`` as a package in the folder ``path`` and return that folder.

    Parameters
    ----------
    flavor
        ``sklearn``, ``xgboost``, ``lightgbm``, ``catboost``, ``pytorch``,
        ``tensorflow``, ``transformers``, ``onnx`` or ``python_function``.
    model
        The fitted model (a pipeline for ``transformers``; bytes, a path or a
        ModelProto for ``onnx``; not used by ``python_function``).
    files
        Extra files or folders copied into the package: a list (kept under
        their own names) or ``{"place/in/package": "local/path"}``. For
        ``python_function`` these are your code and model files.
    signature
        ``{"inputs": [{"name", "type", "shape"?}], "outputs": [...]}``; see
        :func:`infer_signature`.
    input_example
        A few input rows (a DataFrame, records or an array); the first 5 are kept.
    gpu
        Prefer a GPU when the package is served.
    requirements
        Libraries the model needs where it runs (a list, requirements text or
        a requirements file). Defaults to the framework at its current version.
    python_function
        ``"module:Class"`` for the ``python_function`` flavor: the class has
        ``load(path)`` (the package folder) and ``predict(df)``.
    overwrite
        Replace an existing manifest in ``path`` (the folder may already hold
        other files either way).
    flavor_options
        ``serialization="pickle"`` (sklearn); ``torchscript=True`` or
        ``module="pkg.mod:Class"`` + ``init_kwargs={...}`` (pytorch);
        ``serialization="keras" | "saved_model"`` (tensorflow);
        ``task="..."`` (transformers).
    """
    if flavor not in FLAVORS:
        raise PackageError(f"flavor must be one of {list(FLAVORS)}")
    validate_signature(signature)
    dest = Path(path)
    if dest.exists() and not dest.is_dir():
        raise PackageError(f"{dest} exists and is not a folder")
    if (dest / MANIFEST_NAME).exists() and not overwrite:
        raise PackageError(f"{dest} already holds a package (pass overwrite=True to replace it)")
    dest.mkdir(parents=True, exist_ok=True)

    opts = dict(flavor_options)
    if flavor == "python_function":
        if not isinstance(python_function, str) or not _MODULE_RE.match(python_function):
            raise PackageError("python_function must be 'module:Class'")
        if not files:
            raise PackageError("a python_function package needs files= (your code and model files)")
        if model is not None:
            raise PackageError("python_function packages take files=, not model=")
        written: list[str] = []
        options: dict[str, Any] = {}
    else:
        if model is None:
            raise PackageError(f"a {flavor} package needs model=")
        if flavor == "sklearn":
            written, options = _write_sklearn(model, dest, opts)
        elif flavor in ("xgboost", "lightgbm", "catboost"):
            written, options = _write_booster(flavor, model, dest, opts)
        elif flavor == "pytorch":
            written, options = _write_pytorch(model, dest, opts)
        elif flavor == "tensorflow":
            written, options = _write_tensorflow(model, dest, opts)
        elif flavor == "transformers":
            written, options = _write_transformers(model, dest, opts)
        else:
            written, options = _write_onnx(model, dest, opts)
    if opts:
        raise PackageError(f"unknown options for {flavor}: {sorted(opts)}")

    extra = _copy_files(files, dest)
    listed = list(dict.fromkeys([*written, *extra]))
    version = _framework_version(flavor)
    reqs = _requirements(requirements)
    if reqs is None and version and flavor != "python_function":
        reqs = [f"{FRAMEWORKS[flavor]}=={version}"]
    manifest: dict[str, Any] = {
        "format": FORMAT,
        "flavor": flavor,
        "framework": FRAMEWORKS[flavor],
        "framework_version": version,
        "files": listed,
        "options": options,
        "signature": dict(signature) if signature is not None else None,
        "input_example": _example(input_example),
        "requirements": reqs or [],
        "gpu": bool(gpu),
        "created_at": _dt.datetime.now(_dt.UTC).isoformat(timespec="seconds"),
    }
    if flavor == "python_function":
        manifest["python_function"] = python_function
    validate_manifest(manifest, dest)
    (dest / MANIFEST_NAME).write_text(
        json.dumps(manifest, indent=2, default=str, ensure_ascii=False), encoding="utf-8"
    )
    return dest


__all__ = [
    "FLAVORS",
    "FORMAT",
    "MANIFEST_NAME",
    "PackageError",
    "SIGNATURE_TYPES",
    "infer_signature",
    "read_manifest",
    "safe_relpath",
    "save_package",
    "validate_manifest",
    "validate_signature",
]
