"""Read the ``MLmodel`` file of a model folder written in the open MLflow model format.

The format is public: a YAML file next to the model files that lists *flavors* (``sklearn``,
``xgboost``, ``lightgbm``, ``catboost``, ``onnx``, ``python_function`` ...), each with the name of the
file it saved, plus an optional signature, the library versions and a ``requirements.txt``. This reader
is our own (PyYAML ``safe_load`` on a size-capped text, no MLflow code or package involved) and turns
what it finds into the manifest of a model package (``dltrain/package.py``), so the model is served by
the same agent loader as any imported framework model. Nothing in the folder is executed or
unpickled by the server.

A model is accepted when it carries a flavor we can load by file (sklearn, xgboost, lightgbm, catboost,
onnx), directly or as the one a ``python_function`` entry points at. A custom Python model (a class
pickled with its own code) is refused with a coded error: it would need the MLflow runtime. The
``requirements.txt`` is copied to the manifest without any line that names the ``mlflow`` package, so
no environment built from it ever installs it.
"""

from __future__ import annotations

import json
import re
import tarfile
import zipfile
from typing import Any, BinaryIO

import yaml
from fastapi import status

from pycaret_server.dltrain import package as fmt
from pycaret_server.errors import ApiError

MLMODEL = "MLmodel"
MAX_TEXT = 256 * 1024
#: flavor of the format -> (our flavor, key holding the model file, default file)
_LOADABLE: dict[str, tuple[str, str, str]] = {
    "sklearn": ("sklearn", "pickled_model", "model.pkl"),
    "xgboost": ("xgboost", "data", "model.xgb"),
    "lightgbm": ("lightgbm", "data", "model.lgb"),
    "catboost": ("catboost", "data", "model.cb"),
    "onnx": ("onnx", "data", "model.onnx"),
}
_VERSION_KEY = {
    "sklearn": "sklearn_version",
    "xgboost": "xgb_version",
    "lightgbm": "lgb_version",
    "catboost": "catboost_version",
    "onnx": "onnx_version",
}
_LOADER_TO_FLAVOR = {
    "mlflow.sklearn": "sklearn",
    "mlflow.xgboost": "xgboost",
    "mlflow.lightgbm": "lightgbm",
    "mlflow.catboost": "catboost",
    "mlflow.onnx": "onnx",
}
_MLFLOW_REQ = re.compile(r"^\s*mlflow(-[a-z]+)?([\s<>=!~\[;@]|$)", re.IGNORECASE)
_SIG_TYPES = {"double", "float", "long", "integer", "boolean", "string", "binary", "datetime"}


def _unsupported(reason: str, flavors: list[str]) -> ApiError:
    return ApiError(
        status.HTTP_422_UNPROCESSABLE_CONTENT,
        "mlflow_model_unsupported",
        f"this model cannot be served here: {reason}",
        reason=reason,
        flavors=flavors[:12],
    )


def read_member(fh: BinaryIO, rel: str, cap: int = MAX_TEXT) -> bytes | None:
    """One small member of a zip or tar archive, or ``None`` when it is absent (nothing is extracted)."""
    fh.seek(0)
    head = fh.read(4)
    fh.seek(0)
    if head[:2] == b"PK":
        with zipfile.ZipFile(fh) as zf:
            for zi in zf.infolist():
                if not zi.is_dir() and fmt.safe_relpath(zi.filename) == rel:
                    if zi.file_size > cap:
                        raise _unsupported(f"{rel} is too large", [])
                    return zf.read(zi)
        return None
    with tarfile.open(fileobj=fh, mode="r:*") as tf:
        for m in tf:
            if m.isfile() and fmt.safe_relpath(m.name) == rel:
                if m.size > cap:
                    raise _unsupported(f"{rel} is too large", [])
                ex = tf.extractfile(m)
                return ex.read() if ex else b""
    return None


def find_root(members: set[str]) -> str | None:
    """The folder that holds ``MLmodel`` (``""`` for the archive root), or ``None`` when there is none."""
    if MLMODEL in members:
        return ""
    tops = {m.split("/", 1)[0] for m in members if "/" in m}
    for top in sorted(tops):
        if f"{top}/{MLMODEL}" in members:
            return top
    return None


def parse(text: bytes | str) -> dict[str, Any]:
    raw = text.decode("utf-8", "replace") if isinstance(text, bytes) else text
    if len(raw) > MAX_TEXT:
        raise _unsupported("the MLmodel file is too large", [])
    try:
        doc = yaml.safe_load(raw)
    except yaml.YAMLError as exc:
        raise _unsupported("the MLmodel file is not valid YAML", []) from exc
    if not isinstance(doc, dict) or not isinstance(doc.get("flavors"), dict):
        raise _unsupported("the MLmodel file has no flavors", [])
    return doc


def _plain(v: Any) -> str | None:
    return v if isinstance(v, str) and v else None


def pick_flavor(doc: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    """``(format flavor, its section)`` of the first one we can load, native flavors before ``python_function``."""
    flavors: dict[str, Any] = doc["flavors"]
    for name in _LOADABLE:
        if isinstance(flavors.get(name), dict):
            return name, flavors[name]
    pf = flavors.get("python_function")
    if isinstance(pf, dict):
        target = _LOADER_TO_FLAVOR.get(str(pf.get("loader_module")))
        if target and isinstance(flavors.get(target), dict):
            return target, flavors[target]
        raise _unsupported("a custom python_function model needs the MLflow runtime", list(flavors))
    raise _unsupported("no flavor we can load (sklearn, xgboost, lightgbm, catboost, onnx)", list(flavors))


def signature_of(doc: dict[str, Any]) -> dict[str, Any] | None:
    """The model's column signature in our shape; ``None`` when absent or when it uses tensors."""
    sig = doc.get("signature")
    if not isinstance(sig, dict):
        return None

    def cols(raw: Any) -> list[dict[str, Any]] | None:
        try:
            items = json.loads(raw) if isinstance(raw, str) else raw
        except ValueError:
            return None
        if not isinstance(items, list):
            return None
        out = []
        for it in items:
            if not isinstance(it, dict) or it.get("type") not in _SIG_TYPES or not _plain(it.get("name")):
                return None
            out.append({"name": it["name"], "type": it["type"]})
        return out

    ins = cols(sig.get("inputs"))
    if not ins:
        return None
    return {"inputs": ins, "outputs": (cols(sig.get("outputs")) if sig.get("outputs") else None) or []}


def clean_requirements(text: str | None) -> list[str]:
    """Pip requirement lines without comments, options or the ``mlflow`` package."""
    out: list[str] = []
    for line in (text or "").splitlines():
        line = line.strip()
        if not line or line.startswith(("#", "-")) or _MLFLOW_REQ.match(line):
            continue
        out.append(line[:200])
        if len(out) >= 200:
            break
    return out


def manifest_from_mlmodel(
    doc: dict[str, Any], members: set[str], root: str, requirements_text: str | None = None
) -> dict[str, Any]:
    """The package manifest of an MLflow-format model folder at ``root`` inside the archive."""
    name, section = pick_flavor(doc)
    ours, key, default = _LOADABLE[name]
    rel_in = _plain(section.get(key)) or default
    if name == "xgboost" and not _plain(section.get(key)):
        fmt_ = _plain(section.get("model_format")) or "xgb"
        rel_in = f"model.{fmt_}"
    model_file = f"{root}/{rel_in}" if root else rel_in
    safe = fmt.safe_relpath(model_file)
    if safe is None or safe not in members:
        raise _unsupported(f"the model file {rel_in} is not in the folder", [name])
    options: dict[str, Any] = {"model_file": safe, "source": "mlflow-model"}
    reqs = clean_requirements(requirements_text)
    if name == "sklearn":
        options["serialization"] = "joblib" if safe.endswith((".joblib", ".jl")) else "pickle"
        if _plain(section.get("serialization_format")) == "cloudpickle" and not any(
            r.lower().startswith("cloudpickle") for r in reqs
        ):
            reqs.append("cloudpickle")
    raw: dict[str, Any] = {
        "format": fmt.FORMAT,
        "flavor": ours,
        "files": [safe],
        "options": options,
        "signature": signature_of(doc),
        "gpu": False,
    }
    ver = _plain(section.get(_VERSION_KEY.get(name, ""))) if name in _VERSION_KEY else None
    if ver:
        raw["framework_version"] = ver
    if reqs:
        raw["requirements"] = reqs
    return fmt.check_manifest(raw, members)


def requirements_member(fh: BinaryIO, root: str) -> str | None:
    rel = f"{root}/requirements.txt" if root else "requirements.txt"
    data = read_member(fh, rel, 64 * 1024)
    return data.decode("utf-8", "replace") if data is not None else None


def build_zip(files: list[tuple[str, BinaryIO]], dest: BinaryIO) -> int:
    """Write ``(name, stream)`` pairs into a zip at ``dest``; returns the bytes written."""
    with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, src in files:
            with zf.open(name, "w") as out:
                while True:
                    block = src.read(1024 * 1024)
                    if not block:
                        break
                    out.write(block)
    dest.flush()
    return dest.tell()


__all__ = ["manifest_from_mlmodel", "find_root", "parse", "read_member", "build_zip"]
