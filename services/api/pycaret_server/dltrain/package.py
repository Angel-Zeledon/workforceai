"""Our model package format: what the server checks (the JSON manifest, never the model).

A package is a folder with ``mymlflow-package.json`` next to the model files. The
server reads that manifest (bounded JSON), checks the flavor, the file paths and the
signature, and lists archive members without extracting anything. Loading the model
is the agent's job (``agents/package_loader.py``).
"""

from __future__ import annotations

import io
import json
import re
import tarfile
import zipfile
from dataclasses import dataclass, field
from typing import Any, BinaryIO

from fastapi import status

from pycaret_server.errors import ApiError

MANIFEST_NAME = "mymlflow-package.json"
FORMAT = "mymlflow-package/1"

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
#: Library each flavor needs on the serving machine.
FRAMEWORK_OF: dict[str, str] = {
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
SIGNATURE_TYPES = frozenset(
    {"double", "float", "long", "integer", "boolean", "string", "binary", "datetime", "tensor"}
)
#: One imported model file: extension -> flavors it may be.
IMPORT_EXTENSIONS: dict[str, tuple[str, ...]] = {
    ".pkl": ("sklearn", "xgboost", "lightgbm", "catboost"),
    ".pickle": ("sklearn",),
    ".joblib": ("sklearn",),
    ".pt": ("pytorch",),
    ".pth": ("pytorch",),
    ".keras": ("tensorflow",),
    ".h5": ("tensorflow",),
    ".json": ("xgboost",),
    ".ubj": ("xgboost",),
    ".txt": ("lightgbm",),
    ".cbm": ("catboost",),
    ".onnx": ("onnx",),
}
ARCHIVE_EXTENSIONS = (".zip", ".tar.gz", ".tgz", ".tar")
_NAME_RE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.\-]{0,63}$")
_MODULE_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_.]{0,200}:[A-Za-z_][A-Za-z0-9_]{0,100}$")
_MAX_FILES = 5000
_MAX_IO = 64


def _invalid(reason: str) -> ApiError:
    return ApiError(
        status.HTTP_422_UNPROCESSABLE_CONTENT,
        "model_package_invalid",
        f"the model package is not valid: {reason}",
        reason=reason,
    )


def safe_relpath(path: Any) -> str | None:
    """``path`` as a clean relative POSIX path, or ``None`` when it escapes or is odd."""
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


def _plain(v: Any, limit: int) -> str:
    return "".join(ch for ch in str(v) if ch.isprintable())[:limit]


def _check_io(items: Any, what: str) -> list[dict[str, Any]]:
    if not isinstance(items, list) or len(items) > _MAX_IO:
        raise _invalid(f"signature {what} must be a list of at most {_MAX_IO} items")
    out: list[dict[str, Any]] = []
    for it in items:
        if not isinstance(it, dict):
            raise _invalid(f"each signature {what} item must be an object")
        name = it.get("name")
        typ = it.get("type")
        if not isinstance(name, str) or not name or len(name) > 128:
            raise _invalid(f"each signature {what} item needs a name")
        if typ not in SIGNATURE_TYPES:
            raise _invalid(f"signature type of {_plain(name, 40)} must be one of {sorted(SIGNATURE_TYPES)}")
        row: dict[str, Any] = {"name": _plain(name, 128), "type": typ}
        shape = it.get("shape")
        if shape is not None:
            if (
                not isinstance(shape, list)
                or len(shape) > 8
                or not all(isinstance(d, int) and not isinstance(d, bool) and d >= -1 for d in shape)
            ):
                raise _invalid(f"shape of {_plain(name, 40)} must be a list of integers (-1 = any)")
            row["shape"] = shape
        out.append(row)
    return out


def check_signature(sig: Any) -> dict[str, Any] | None:
    """A clean ``{inputs, outputs}`` signature, ``None`` when absent."""
    if sig is None:
        return None
    if not isinstance(sig, dict):
        raise _invalid("signature must be an object with inputs and outputs")
    return {
        "inputs": _check_io(sig.get("inputs") or [], "inputs"),
        "outputs": _check_io(sig.get("outputs") or [], "outputs"),
    }


def check_manifest(raw: Any, members: set[str] | None = None) -> dict[str, Any]:
    """Validate a manifest; returns the cleaned copy the server stores.

    ``members`` (the archive's file names) lets every referenced file be checked.
    """
    if not isinstance(raw, dict):
        raise _invalid("the manifest must be a JSON object")
    if raw.get("format") != FORMAT:
        raise _invalid(f"format must be {FORMAT}")
    flavor = raw.get("flavor")
    if flavor not in FLAVORS:
        raise _invalid(f"flavor must be one of {list(FLAVORS)}")
    files = raw.get("files")
    if not isinstance(files, list) or not files or len(files) > _MAX_FILES:
        raise _invalid("files must list the model files (1 or more)")
    clean_files: list[str] = []
    for f in files:
        rel = safe_relpath(f)
        if rel is None:
            raise _invalid("every file path must be relative and stay inside the package")
        if members is not None and rel not in members and not any(m.startswith(rel + "/") for m in members):
            raise _invalid(f"{_plain(rel, 80)} is listed but not in the package")
        clean_files.append(rel)
    out: dict[str, Any] = {
        "format": FORMAT,
        "flavor": flavor,
        "files": clean_files,
        "signature": check_signature(raw.get("signature")),
        "gpu": bool(raw.get("gpu", False)),
    }
    fw = raw.get("framework_version")
    if fw is not None:
        out["framework_version"] = _plain(fw, 32)
    opts = raw.get("options") or {}
    if not isinstance(opts, dict):
        raise _invalid("options must be an object")
    clean_opts: dict[str, Any] = {}
    for k, v in list(opts.items())[:40]:
        key = _plain(k, 64)
        if isinstance(v, (str, int, float, bool)) or v is None:
            clean_opts[key] = _plain(v, 512) if isinstance(v, str) else v
        elif isinstance(v, (dict, list)) and len(json.dumps(v)) <= 16_384:
            clean_opts[key] = v
    if flavor == "python_function":
        entry = raw.get("python_function") or clean_opts.get("python_function")
        if not isinstance(entry, str) or not _MODULE_RE.match(entry):
            raise _invalid("python_function must be 'module:Class'")
        out["python_function"] = entry
    if flavor == "pytorch":
        mode = clean_opts.get("mode", "torchscript")
        if mode not in ("torchscript", "state_dict"):
            raise _invalid("pytorch mode must be torchscript or state_dict")
        if mode == "state_dict" and not (
            isinstance(clean_opts.get("module"), str) and _MODULE_RE.match(clean_opts["module"])
        ):
            raise _invalid("a pytorch state_dict package needs options.module 'module:Class'")
        clean_opts["mode"] = mode
    out["options"] = clean_opts
    reqs = raw.get("requirements")
    if reqs is not None:
        if not isinstance(reqs, list) or len(reqs) > 200 or not all(isinstance(r, str) for r in reqs):
            raise _invalid("requirements must be a list of strings")
        out["requirements"] = [_plain(r, 200) for r in reqs]
    ex = raw.get("input_example")
    if ex is not None and len(json.dumps(ex, default=str)) <= 32_768:
        out["input_example"] = ex
    return out


@dataclass
class ArchiveInfo:
    """What an archive holds, read without extracting it."""

    kind: str  # zip | tar
    members: set[str] = field(default_factory=set)
    sizes: dict[str, int] = field(default_factory=dict)
    unpacked: int = 0
    files: int = 0
    manifest: dict[str, Any] | None = None


def inspect_archive(
    fh: BinaryIO, *, max_files: int, max_unpacked: int, manifest_cap: int = 256 * 1024
) -> ArchiveInfo:
    """List a zip / tar(.gz) safely: no absolute paths, no ``..``, no links, bounded size.

    The manifest (when present at the root) is parsed as JSON; nothing else is read.
    """
    fh.seek(0)
    head = fh.read(4)
    fh.seek(0)
    if head[:2] == b"PK":
        return _inspect_zip(fh, max_files, max_unpacked, manifest_cap)
    try:
        tf = tarfile.open(fileobj=fh, mode="r:*")
    except (tarfile.TarError, OSError, EOFError) as exc:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "training_archive_invalid",
            "the file is not a zip or tar.gz archive",
            reason="format",
        ) from exc
    info = ArchiveInfo(kind="tar")
    with tf:
        for m in tf:
            _admit(info, m.name, m.size if m.isfile() else 0, max_files, max_unpacked,
                   bad=not (m.isfile() or m.isdir()), is_file=m.isfile())
            if m.isfile() and safe_relpath(m.name) == MANIFEST_NAME:
                if m.size > manifest_cap:
                    raise _invalid("the manifest is too large")
                ex = tf.extractfile(m)
                info.manifest = _json(ex.read() if ex else b"")
    return info


def _inspect_zip(fh: BinaryIO, max_files: int, max_unpacked: int, manifest_cap: int) -> ArchiveInfo:
    try:
        zf = zipfile.ZipFile(fh)
    except (zipfile.BadZipFile, OSError) as exc:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "training_archive_invalid",
            "the file is not a zip or tar.gz archive",
            reason="format",
        ) from exc
    info = ArchiveInfo(kind="zip")
    with zf:
        for zi in zf.infolist():
            # A symlink in a zip is a file whose mode says link: refuse it.
            is_link = (zi.external_attr >> 16) & 0o170000 == 0o120000
            _admit(info, zi.filename, 0 if zi.is_dir() else zi.file_size, max_files, max_unpacked,
                   bad=is_link, is_file=not zi.is_dir())
            if not zi.is_dir() and safe_relpath(zi.filename) == MANIFEST_NAME:
                if zi.file_size > manifest_cap:
                    raise _invalid("the manifest is too large")
                info.manifest = _json(zf.read(zi))
    return info


def _admit(
    info: ArchiveInfo, name: str, size: int, max_files: int, max_unpacked: int, *, bad: bool,
    is_file: bool = True,
) -> None:
    rel = safe_relpath(name)
    if bad or rel is None:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "training_archive_invalid",
            "the archive has a link or a path outside its folder",
            reason="path",
        )
    info.members.add(rel)
    info.sizes[rel] = int(size)
    info.files += 1 if is_file else 0
    info.unpacked += int(size)
    if len(info.members) > max_files:
        raise ApiError(
            status.HTTP_413_CONTENT_TOO_LARGE,
            "training_archive_too_many_files",
            f"the archive has more than {max_files} files",
            max=max_files,
        )
    if info.unpacked > max_unpacked:
        raise ApiError(
            status.HTTP_413_CONTENT_TOO_LARGE,
            "training_archive_too_large",
            "the archive is too large once unpacked",
            max=max_unpacked,
        )


def _json(data: bytes) -> dict[str, Any]:
    try:
        obj = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise _invalid("the manifest is not valid JSON") from exc
    if not isinstance(obj, dict):
        raise _invalid("the manifest must be a JSON object")
    return obj


def strip_root(info: ArchiveInfo) -> str:
    """The single top folder every member shares ("" when none); imports of a zipped folder."""
    tops = {m.split("/", 1)[0] for m in info.members}
    if len(tops) == 1:
        top = next(iter(tops))
        if any("/" in m for m in info.members):
            return top
    return ""


def manifest_for_import(
    *, flavor: str, filename: str, info: ArchiveInfo | None, signature: Any, gpu: bool
) -> dict[str, Any]:
    """Build a manifest for an externally trained model that came without one."""
    if flavor not in FLAVORS or flavor == "python_function":
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "model_import_flavor_unsupported",
            "pick the library the model was trained with",
            flavors=[f for f in FLAVORS if f != "python_function"],
        )
    options: dict[str, Any] = {}
    if info is None:
        lower = filename.lower()
        ext = next((e for e in IMPORT_EXTENSIONS if lower.endswith(e)), None)
        if ext is None or flavor not in IMPORT_EXTENSIONS[ext]:
            raise ApiError(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "model_import_file_unsupported",
                "this file type does not match the chosen library",
                flavor=flavor,
            )
        files = ["model" + ext]
        if flavor == "pytorch":
            options["mode"] = "torchscript"
    else:
        root = strip_root(info)
        if flavor not in ("tensorflow", "transformers", "onnx", "pytorch", "sklearn",
                          "xgboost", "lightgbm", "catboost"):
            raise _invalid("unsupported flavor")
        files = [root] if root else sorted(info.members)[:_MAX_FILES]
        if flavor == "pytorch":
            options["mode"] = "torchscript"
        if flavor == "transformers":
            options.setdefault("task", None)
    return check_manifest(
        {"format": FORMAT, "flavor": flavor, "files": files, "signature": signature,
         "gpu": gpu, "options": options}
    )


def read_signature_param(raw: str | None) -> Any:
    """The ``signature`` query parameter (JSON text) of an import."""
    if not raw:
        return None
    if len(raw) > 16_384:
        raise _invalid("the signature is too large")
    try:
        return json.loads(raw)
    except ValueError as exc:
        raise _invalid("the signature is not valid JSON") from exc


def bytes_io(data: bytes) -> BinaryIO:
    return io.BytesIO(data)
