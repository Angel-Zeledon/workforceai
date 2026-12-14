"""Which kind of model file an upload is, from its name and its first bytes (never by loading it)."""

from __future__ import annotations

from dataclasses import dataclass

from fastapi import status

from pycaret_server.errors import ApiError

ONNX = "onnx"
PICKLE = "pickle"
XGB_JSON = "xgboost_json"
XGB_UBJ = "xgboost_ubj"
LGB_TXT = "lightgbm_txt"
CAT_CBM = "catboost_cbm"


@dataclass(frozen=True)
class Format:
    key: str
    #: True when loading the file runs code (needs ``models.upload_executable``).
    executable: bool
    #: Name the sandbox gives the file (the libraries read the extension).
    stored_name: str
    #: Library that must be installed to load it (``None``: always available).
    library: str | None
    extensions: tuple[str, ...]


FORMATS: dict[str, Format] = {
    ONNX: Format(ONNX, False, "model.onnx", None, (".onnx",)),
    PICKLE: Format(PICKLE, True, "model.pkl", None, (".pkl", ".pickle", ".joblib", ".sav")),
    XGB_JSON: Format(XGB_JSON, False, "model.json", "xgboost", (".json",)),
    XGB_UBJ: Format(XGB_UBJ, False, "model.ubj", "xgboost", (".ubj",)),
    LGB_TXT: Format(LGB_TXT, False, "model.txt", "lightgbm", (".txt",)),
    CAT_CBM: Format(CAT_CBM, False, "model.cbm", "catboost", (".cbm",)),
}

# joblib writes a pickle, optionally compressed: zlib / gzip / bz2 / xz / lzma / lz4.
_PICKLE_MAGIC = (b"\x80", b"\x78", b"\x1f\x8b", b"BZh", b"\xfd7zXZ", b"\x5d\x00\x00", b"\x04\x22\x4d\x18")


def _unsupported(filename: str) -> ApiError:
    return ApiError(
        status.HTTP_422_UNPROCESSABLE_CONTENT,
        "model_upload_format_unsupported",
        f"{filename} is not a model file this server can import. Use ONNX, a scikit-learn "
        "pickle / joblib file, or an XGBoost, LightGBM or CatBoost model file.",
        filename=filename,
    )


def detect(filename: str, head: bytes) -> Format:
    """The file's format; 422 ``model_upload_format_unsupported`` when it is none we take.

    The extension proposes, the first bytes confirm: a pickle renamed ``.json`` is still a
    pickle (and is treated as one), and a text file named ``.pkl`` is refused.
    """
    name = (filename or "").strip()[:255] or "model"
    lower = name.lower()
    if lower.endswith((".zip", ".tar", ".gz")) or lower.endswith("/mlmodel"):
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "model_upload_use_importer",
            "Folders and archives in the MLflow model format are brought in with the run "
            "importer, not as one file.",
        )
    if head[:1] == b"\x80":  # a pickle, whatever its name says
        return FORMATS[PICKLE]
    for fmt in FORMATS.values():
        if lower.endswith(fmt.extensions):
            if fmt.key == PICKLE and not head.startswith(_PICKLE_MAGIC):
                raise _unsupported(name)
            if fmt.key == XGB_JSON and not head.lstrip()[:1] == b"{":
                raise _unsupported(name)
            if fmt.key == LGB_TXT and not head.startswith(b"tree"):
                raise _unsupported(name)
            if fmt.key == CAT_CBM and not head.startswith(b"CBM1"):
                raise _unsupported(name)
            return fmt
    raise _unsupported(name)


def library_installed(fmt: Format) -> bool:
    if fmt.library is None:
        return True
    from importlib.util import find_spec

    return find_spec(fmt.library) is not None
