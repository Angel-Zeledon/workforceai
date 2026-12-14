"""Load and run ONE uploaded model file (pickle / joblib / native booster) in a throw-away process.

Started by :mod:`pycaret_server.model_upload.sandbox` as ``python -I child.py <model file>``.
It is a plain script on purpose: it imports nothing from ``pycaret_server``. The first stdin
line is the envelope (``{"mode", "limits", "work", "allow_read", "modules", "request"}``);
in ``inspect`` mode one JSON line answers it, in ``serve`` mode the model is loaded once and
every further stdin line is a prediction request answered by one JSON line.

A pickle is a program. What contains it here, outermost first:

1. this process: scrubbed environment (no secrets), its own session, killed by the parent on
   any timeout or overrun and restarted on the next call;
2. resource limits set and VERIFIED before the file is opened (address space, CPU seconds,
   file size, open files, no core dumps);
3. a network namespace of its own when the kernel allows it (``unshare``); otherwise
4. an audit hook (it cannot be removed once installed) that refuses: starting programs
   (``os.system``, ``exec*``, ``spawn``, ``fork``, ``subprocess``), sockets, loading native
   libraries from outside the Python installation, writing outside the scratch directory,
   reading outside the Python installation / system libraries (so no ``/proc/<api pid>``,
   no data directory, no mounted secrets), and every pickle global that is not on the
   allowlist (``pickle.find_class``: also the nested loads inside joblib).

The hook is defence in depth, not a proof: native code can do what it likes. The process
boundary and the limits are what contain such code; see the operator notes in the docs.
"""

from __future__ import annotations

import json
import math
import os
import sys
from typing import Any

sys.dont_write_bytecode = True

# ------------------------------------------------------------------ the allowlist
#: Top-level modules whose globals a pickle may name.
BASE_MODULES = frozenset(
    {
        "sklearn",
        "numpy",
        "scipy",
        "pandas",
        "joblib",
        "xgboost",
        "lightgbm",
        "catboost",
        "imblearn",
        "category_encoders",
        "pycaret",
        "collections",
        "copyreg",
        "_codecs",
        "builtins",
        "datetime",
        "decimal",
        "functools",
        "enum",
        "uuid",
    }
)
#: Only these names of these modules.
NARROW = {
    "builtins": frozenset(
        "set frozenset slice complex bytearray range object dict list tuple int float str bool bytes".split()
    ),
    "functools": frozenset({"partial"}),
    "collections": frozenset({"OrderedDict", "defaultdict", "deque", "Counter"}),
    "copyreg": frozenset({"_reconstructor", "__newobj__", "__newobj_ex__"}),
    "_codecs": frozenset({"encode"}),
    "uuid": frozenset({"UUID", "SafeUUID"}),
}
_DENY_PREFIX = (
    "load",
    "read",
    "open",
    "exec",
    "eval",
    "system",
    "popen",
    "spawn",
    "compile",
    "__import__",
    "getattr",
    "setattr",
    "delattr",
    "globals",
    "locals",
    "vars",
    "dump",
    "save",
    "to_pickle",
    "write",
    "fromfile",
    "tofile",
    "memmap",
    "remove",
    "unlink",
    "rmtree",
)
_DENY_SEGMENTS = frozenset(
    {"testing", "_testing", "tests", "distutils", "f2py", "ctypeslib", "io", "_pytesttester", "conftest"}
)


class Blocked(PermissionError):
    """Something the uploaded file tried to do was refused."""

    def __init__(self, code: str, what: str) -> None:
        super().__init__(f"{code}: {what}")
        self.code = code
        self.what = what


def global_allowed(module: str, name: str, modules: frozenset[str]) -> bool:
    top = module.split(".", 1)[0]
    if top not in modules:
        return False
    if top in NARROW:
        return module == top and name in NARROW[top]
    if any(seg in _DENY_SEGMENTS or "npyio" in seg for seg in module.split(".")):
        return False
    last = name.rsplit(".", 1)[-1].lower()
    return not last.startswith(_DENY_PREFIX) and "pickle" not in last


# ------------------------------------------------------------------ the audit hook
_ALWAYS_BLOCKED = (
    "os.system",
    "os.exec",
    "os.posix_spawn",
    "os.spawn",
    "os.fork",
    "os.forkpty",
    "os.kill",
    "os.killpg",
    "subprocess.Popen",
    "socket.",
    "pty.spawn",
    "webbrowser.open",
    "urllib.Request",
    "http.client.connect",
    "ftplib.",
    "smtplib.",
    "imaplib.",
    "poplib.",
    "telnetlib.",
    "sys.remote_exec",
)
_WRITE_EVENTS = frozenset(
    {
        "os.remove",
        "os.rename",
        "os.rmdir",
        "os.mkdir",
        "os.chmod",
        "os.chown",
        "os.truncate",
        "os.symlink",
        "os.link",
        "os.utime",
        "os.chflags",
        "os.lchflags",
        "shutil.copyfile",
        "shutil.copymode",
        "shutil.copystat",
        "shutil.copytree",
        "shutil.rmtree",
        "shutil.move",
        "shutil.chown",
    }
)
_READ_EVENTS = frozenset({"os.listdir", "os.scandir", "glob.glob", "os.walk"})
_W_FLAGS = os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_APPEND | os.O_TRUNC
#: Native libraries a numeric stack legitimately opens from system directories.
_SYSTEM_LIBS = ("libgomp", "libiomp", "libomp", "libopenblas", "libblas", "libmkl", "libflexiblas", "libcblas")


class Guard:
    def __init__(self, work: str, allow_read: list[str], modules: frozenset[str]) -> None:
        self.work = os.path.realpath(work)
        pid = str(os.getpid())
        reads = [os.path.realpath(p) for p in allow_read if p and os.path.isabs(p)]
        reads += [f"/proc/{pid}", "/proc/self", "/proc/thread-self", "/proc/cpuinfo", "/proc/meminfo",
                  "/proc/stat", "/dev/null", "/dev/urandom", "/dev/random", "/sys/fs/cgroup",
                  "/sys/devices/system/cpu"]
        self.reads = tuple(sorted({r.rstrip("/") or "/" for r in reads}))
        self.libs = tuple(sorted({os.path.realpath(p).rstrip("/") for p in (sys.prefix, sys.base_prefix)}
                                 | {r for r in self.reads if "site-packages" in r or "dist-packages" in r}))
        self.modules = modules
        self.armed = False  # pickle globals are only checked once the file is being read
        self._busy = False
        self.events: list[str] = []

    @staticmethod
    def _under(path: str, roots: tuple[str, ...]) -> bool:
        return any(path == r or path.startswith(r + "/") or r == "/" for r in roots)

    def _real(self, path: Any) -> str | None:
        if isinstance(path, int):
            return None  # an already-open descriptor
        if isinstance(path, bytes):
            path = os.fsdecode(path)
        if not isinstance(path, str):
            path = os.fspath(path)
        return os.path.realpath(path)

    def _check_read(self, path: Any) -> None:
        real = self._real(path)
        if real is not None and not (self._under(real, (self.work,)) or self._under(real, self.reads)):
            raise Blocked("read_blocked", real[:120])

    def _check_write(self, path: Any) -> None:
        real = self._real(path)
        if real is not None and not self._under(real, (self.work,)) and real != "/dev/null":
            raise Blocked("write_blocked", real[:120])

    def __call__(self, event: str, args: tuple[Any, ...]) -> None:
        if self._busy:
            return
        self._busy = True
        try:
            self._handle(event, args)
        finally:
            self._busy = False

    def _handle(self, event: str, args: tuple[Any, ...]) -> None:
        if event.startswith(_ALWAYS_BLOCKED):
            self.events.append(event)
            raise Blocked("operation_blocked", event)
        if event == "open":
            path, mode, flags = (list(args) + [None, None, None])[:3]
            writing = (isinstance(mode, str) and any(c in mode for c in "wax+")) or (
                isinstance(flags, int) and flags & _W_FLAGS
            )
            if writing:
                self._check_write(path)
            else:
                self._check_read(path)
        elif event in _WRITE_EVENTS:
            for p in args[:2]:
                if isinstance(p, (str, bytes, os.PathLike)):
                    self._check_write(p)
        elif event in _READ_EVENTS and args:
            if isinstance(args[0], (str, bytes, os.PathLike)):
                self._check_read(args[0])
        elif event == "ctypes.dlopen":
            name = args[0] if args else None
            if not isinstance(name, str) or "/" not in name:
                raise Blocked("library_blocked", str(name)[:80])
            real = os.path.realpath(name)
            base = os.path.basename(real)
            if not (self._under(real, self.libs) or base.startswith(_SYSTEM_LIBS)):
                raise Blocked("library_blocked", base[:80])
        elif event == "pickle.find_class" and self.armed:
            module, name = str(args[0]), str(args[1])
            if not global_allowed(module, name, self.modules):
                top = module.split(".", 1)[0]
                import importlib.util

                try:
                    present = importlib.util.find_spec(top) is not None
                except (ImportError, ValueError):
                    present = False
                if not present:
                    raise ModuleNotFoundError(f"No module named {top!r}", name=top)
                raise Blocked("global_not_allowed", f"{module}.{name}"[:120])


# ------------------------------------------------------------------ helpers
def _say(obj: dict[str, Any]) -> None:
    sys.stdout.write(json.dumps(obj, allow_nan=False, default=str) + "\n")
    sys.stdout.flush()


def _clean(value: Any) -> Any:
    if isinstance(value, list):
        return [_clean(v) for v in value]
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if hasattr(value, "item") and not isinstance(value, (str, bytes)):
        try:
            return _clean(value.item())
        except (ValueError, AttributeError):
            return str(value)
    if isinstance(value, (str, int, bool)) or value is None:
        return value
    return str(value)


def _set_limits(limits: dict[str, Any]) -> bool:
    try:
        import resource
    except ImportError:  # pragma: no cover - Windows dev machines: only the parent timeout
        return True
    mem = int(limits["memory_bytes"])
    cpu = int(limits["cpu_seconds"])
    fsize = int(limits["file_bytes"])
    wanted = (
        (resource.RLIMIT_AS, mem, mem),
        (resource.RLIMIT_CPU, cpu, cpu + 5),
        (resource.RLIMIT_CORE, 0, 0),
        # Not 0: native libraries write a few bytes at start-up and would be killed (SIGXFSZ).
        (resource.RLIMIT_FSIZE, fsize, fsize),
        (resource.RLIMIT_NOFILE, 256, 256),
    )
    for res, soft, hard in wanted:
        try:
            resource.setrlimit(res, (soft, hard))
            if resource.getrlimit(res) != (soft, hard):
                return False
        except (ValueError, OSError):
            return False
    return True


def _isolate_network() -> str:
    try:
        os.unshare(os.CLONE_NEWNET)  # type: ignore[attr-defined]
        return "namespace"
    except (AttributeError, OSError):
        return "audit"


def _versions() -> dict[str, str]:
    from importlib import metadata

    out = {"python": ".".join(str(v) for v in sys.version_info[:3])}
    for dist, key in (
        ("scikit-learn", "sklearn"),
        ("numpy", "numpy"),
        ("pandas", "pandas"),
        ("scipy", "scipy"),
        ("joblib", "joblib"),
        ("xgboost", "xgboost"),
        ("xgboost-cpu", "xgboost"),
        ("lightgbm", "lightgbm"),
        ("catboost", "catboost"),
        ("skl2onnx", "skl2onnx"),
    ):
        if key in out:
            continue
        try:
            out[key] = metadata.version(dist)
        except metadata.PackageNotFoundError:
            pass
    return out


# ------------------------------------------------------------------ loading
class Adapter:
    """What every format looks like once loaded: names, task, classes, predict(df)."""

    framework = "sklearn"
    estimator = ""
    task = "regression"
    columns: list[str] | None = None
    n_features: int | None = None
    classes: list[Any] | None = None
    has_proba = False
    #: ``index`` when ``predict`` returns class positions (native boosters) rather than labels.
    pred_kind = "label"
    file_versions: dict[str, Any] = {}

    def predict(self, df: Any) -> Any:  # pragma: no cover - overridden
        raise NotImplementedError

    def predict_proba(self, df: Any) -> Any:  # pragma: no cover - overridden
        raise NotImplementedError


class SklearnAdapter(Adapter):
    def __init__(self, model: Any, file_versions: dict[str, Any]) -> None:
        if not callable(getattr(model, "predict", None)):
            raise Blocked("not_a_model", type(model).__name__[:80])
        self.model = model
        final = model.steps[-1][1] if getattr(model, "steps", None) else model
        mod = type(final).__module__.split(".", 1)[0]
        self.framework = mod if mod in ("sklearn", "xgboost", "lightgbm", "catboost", "imblearn") else "other"
        self.estimator = (("Pipeline:" if final is not model else "") + type(final).__name__)[:120]
        self.task = self._task(model, final)
        names = getattr(model, "feature_names_in_", None)
        if names is None and getattr(model, "steps", None):
            names = getattr(model.steps[0][1], "feature_names_in_", None)
        self.columns = [str(n) for n in names] if names is not None else None
        n = getattr(model, "n_features_in_", None)
        self.n_features = int(n) if isinstance(n, (int,)) or hasattr(n, "__index__") else None
        classes = getattr(model, "classes_", None)
        self.classes = [_clean(c) for c in classes] if classes is not None else None
        self.has_proba = self.task == "classification" and hasattr(model, "predict_proba")
        self.file_versions = file_versions

    @staticmethod
    def _task(model: Any, final: Any) -> str:
        try:
            from sklearn.base import is_classifier, is_regressor

            if is_classifier(model) or is_classifier(final):
                return "classification"
            if is_regressor(model) or is_regressor(final):
                return "regression"
        except Exception:  # noqa: BLE001 - very old / foreign estimators
            pass
        return "classification" if hasattr(model, "classes_") else "regression"

    def predict(self, df: Any) -> Any:
        return self.model.predict(df)

    def predict_proba(self, df: Any) -> Any:
        return self.model.predict_proba(df)


class XgbAdapter(Adapter):
    framework = "xgboost"

    def __init__(self, path: str) -> None:
        import xgboost

        self._xgb = xgboost
        b = xgboost.Booster()
        b.load_model(path)
        self.booster = b
        cfg = json.loads(b.save_config())
        learner = cfg.get("learner", {})
        self.objective = str(learner.get("objective", {}).get("name", ""))
        self.estimator = f"Booster:{self.objective}"[:120]
        n_class = int(learner.get("learner_model_param", {}).get("num_class", "0") or 0)
        self.columns = list(b.feature_names) if b.feature_names else None
        self.n_features = int(b.num_features())
        if self.objective.startswith(("binary:", "multi:")):
            self.task = "classification"
            self.classes = list(range(max(2, n_class)))
            self.has_proba = self.objective != "multi:softmax" and self.objective != "binary:hinge"
            self.pred_kind = "index"
        self.file_versions = {"xgboost": ".".join(str(v) for v in cfg.get("version", []))} if cfg.get("version") else {}

    def _dm(self, df: Any) -> Any:
        if self.columns:
            return self._xgb.DMatrix(df[self.columns])
        return self._xgb.DMatrix(df.to_numpy())

    def _raw(self, df: Any) -> Any:
        import numpy as np

        return np.asarray(self.booster.predict(self._dm(df)))

    def predict_proba(self, df: Any) -> Any:
        import numpy as np

        p = self._raw(df)
        return np.column_stack([1 - p, p]) if p.ndim == 1 else p

    def predict(self, df: Any) -> Any:
        if self.task != "classification":
            return self._raw(df)
        if not self.has_proba:
            return self._raw(df).astype(int)
        return self.predict_proba(df).argmax(axis=1)


class LgbAdapter(Adapter):
    framework = "lightgbm"

    def __init__(self, path: str) -> None:
        import lightgbm

        b = lightgbm.Booster(model_file=path)
        self.booster = b
        obj = str(b.dump_model(num_iteration=1).get("objective", "")).split(" ")[0]
        self.estimator = f"Booster:{obj}"[:120]
        names = b.feature_name()
        self.columns = [str(n) for n in names] if names else None
        self.n_features = int(b.num_feature())
        if obj in ("binary", "multiclass", "multiclassova", "cross_entropy"):
            self.task = "classification"
            n = int(b.dump_model(num_iteration=1).get("num_class", 1) or 1)
            self.classes = list(range(max(2, n)))
            self.has_proba = True
            self.pred_kind = "index"

    def _raw(self, df: Any) -> Any:
        import numpy as np

        return np.asarray(self.booster.predict(df[self.columns] if self.columns else df.to_numpy()))

    def predict_proba(self, df: Any) -> Any:
        import numpy as np

        p = self._raw(df)
        return np.column_stack([1 - p, p]) if p.ndim == 1 else p

    def predict(self, df: Any) -> Any:
        if self.task != "classification":
            return self._raw(df)
        return self.predict_proba(df).argmax(axis=1)


class CatAdapter(Adapter):
    framework = "catboost"

    def __init__(self, path: str) -> None:
        import catboost

        probe = catboost.CatBoost()
        probe.load_model(path)
        loss = str(probe.get_all_params().get("loss_function", ""))
        self.estimator = f"CatBoost:{loss}"[:120]
        if loss in ("Logloss", "CrossEntropy", "MultiClass", "MultiClassOneVsAll"):
            self.task = "classification"
            self.model = catboost.CatBoostClassifier()
            self.model.load_model(path)
            self.classes = [_clean(c) for c in getattr(self.model, "classes_", [])] or None
            self.has_proba = True
        else:
            self.model = catboost.CatBoostRegressor()
            self.model.load_model(path)
        names = getattr(self.model, "feature_names_", None)
        self.columns = [str(n) for n in names] if names else None
        self.n_features = len(self.columns) if self.columns else None
        self.file_versions = {}  # a .cbm file does not record the library version that wrote it

    def predict(self, df: Any) -> Any:
        import numpy as np

        out = np.asarray(self.model.predict(df[self.columns] if self.columns else df))
        return out.reshape(-1) if out.ndim > 1 and out.shape[1] == 1 else out

    def predict_proba(self, df: Any) -> Any:
        return self.model.predict_proba(df[self.columns] if self.columns else df)


def _load_pickle(path: str, guard: Guard) -> SklearnAdapter:
    import warnings

    import joblib

    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        guard.armed = True
        try:
            model = joblib.load(path)
        finally:
            guard.armed = False
    file_versions: dict[str, Any] = {}
    notes: list[str] = []
    for w in caught:
        orig = getattr(w.message, "original_sklearn_version", None)
        if orig:
            file_versions["sklearn"] = str(orig)
        else:
            notes.append(str(w.message)[:200])
    with open(path, "rb") as fh:
        head = fh.read(2)
    if head[:1] == b"\x80" and len(head) == 2:
        file_versions["pickle_protocol"] = head[1]
    adapter = SklearnAdapter(model, file_versions)
    adapter.load_notes = notes[:5]  # type: ignore[attr-defined]
    return adapter


def load(fmt: str, path: str, guard: Guard) -> Adapter:
    if fmt == "pickle":
        return _load_pickle(path, guard)
    if fmt in ("xgboost_json", "xgboost_ubj"):
        return XgbAdapter(path)
    if fmt == "lightgbm_txt":
        return LgbAdapter(path)
    if fmt == "catboost_cbm":
        return CatAdapter(path)
    raise Blocked("format_unsupported", fmt[:40])


# ------------------------------------------------------------------ predicting
def _frame(columns: list[str], rows: list[list[Any]]) -> Any:
    import pandas as pd

    df = pd.DataFrame(rows, columns=columns)
    for c in df.columns:  # JSON numbers arrive as objects when a column has nulls
        if df[c].dtype == object:
            conv = pd.to_numeric(df[c], errors="coerce")
            if conv.notna().sum() == df[c].notna().sum():
                df[c] = conv
    return df


def _run(adapter: Adapter, df: Any, proba: bool) -> dict[str, Any]:
    import numpy as np

    pred = np.asarray(adapter.predict(df))
    if pred.ndim > 1:
        pred = pred.reshape(len(df), -1)[:, 0]
    out: dict[str, Any] = {"pred": _clean(pred.tolist())}
    if proba and adapter.has_proba:
        p = np.asarray(adapter.predict_proba(df), dtype=float)
        out["proba"] = _clean(p.tolist())
    return out


def _columns(adapter: Adapter, req: dict[str, Any], warnings: list[dict[str, Any]]) -> list[str]:
    declared = [str(c) for c in (req.get("columns") or []) if isinstance(c, str) and c]
    sample_cols = [str(c) for c in (req.get("sample_columns") or [])]
    if adapter.columns:
        if declared and declared != adapter.columns:
            warnings.append({"code": "columns_ignored", "params": {"count": len(adapter.columns)}})
        return adapter.columns
    n = adapter.n_features
    for cand in (declared, sample_cols):
        if cand and (n is None or len(cand) == n):
            return cand
    if n:
        warnings.append({"code": "columns_generated", "params": {"count": n}})
        return [f"f{i}" for i in range(n)]
    raise Blocked("schema_required", "")


def _try_onnx(adapter: Adapter, df: Any, native: dict[str, Any], work: str, max_bytes: int) -> dict[str, Any]:
    """Convert a scikit-learn model to ONNX and keep it only when it answers like the original."""
    if not isinstance(adapter, SklearnAdapter) or adapter.framework not in ("sklearn",):
        return {"status": "not_supported"}
    try:
        import numpy as np
        import onnxruntime as ort
        from skl2onnx import to_onnx
        from skl2onnx.common.data_types import FloatTensorType, StringTensorType
    except ImportError:
        return {"status": "unavailable"}
    cols = list(df.columns)
    numeric = all(df[c].dtype.kind in "biuf" for c in cols)
    model = adapter.model
    final = model.steps[-1][1] if getattr(model, "steps", None) else model
    options = {id(final): {"zipmap": False}} if adapter.task == "classification" else None
    try:
        if numeric and len(cols) > 1:
            initial = [("input", FloatTensorType([None, len(cols)]))]
            feed = {"input": df[cols].to_numpy().astype(np.float32)}
            layout = "single"
        else:
            initial = [
                (c, FloatTensorType([None, 1]) if df[c].dtype.kind in "biuf" else StringTensorType([None, 1]))
                for c in cols
            ]
            feed = {
                c: (df[c].to_numpy().astype(np.float32) if df[c].dtype.kind in "biuf" else df[c].astype(str).to_numpy()).reshape(-1, 1)
                for c in cols
            }
            layout = "columns"
        onx = to_onnx(model, initial_types=initial, options=options)
        data = onx.SerializeToString()
    except Exception as exc:  # noqa: BLE001 - many estimators have no converter
        return {"status": "failed", "reason": type(exc).__name__[:60]}
    if len(data) > max_bytes:
        return {"status": "too_large"}
    try:
        so = ort.SessionOptions()
        so.intra_op_num_threads = 1
        so.inter_op_num_threads = 1
        sess = ort.InferenceSession(data, sess_options=so, providers=["CPUExecutionProvider"])
        outs = sess.run(None, feed)
    except Exception as exc:  # noqa: BLE001
        return {"status": "failed", "reason": type(exc).__name__[:60]}
    label = np.asarray(outs[0]).reshape(len(df), -1)[:, 0]
    if adapter.task == "classification":
        same = [str(a) for a in label.tolist()] == [str(b) for b in native["pred"]]
        if same and "proba" in native and len(outs) > 1:
            same = bool(np.allclose(np.asarray(outs[1], dtype=float), np.asarray(native["proba"], dtype=float), atol=1e-4))
    else:
        ref = np.asarray(native["pred"], dtype=float)
        same = bool(np.allclose(label.astype(float), ref, rtol=1e-3, atol=1e-4))
    if not same:
        return {"status": "mismatch"}
    with open(os.path.join(work, "converted.onnx"), "wb") as fh:
        fh.write(data)
    return {"status": "converted", "layout": layout, "file": "converted.onnx"}


def do_inspect(adapter: Adapter, req: dict[str, Any], work: str, limits: dict[str, Any]) -> dict[str, Any]:
    warnings: list[dict[str, Any]] = []
    columns = _columns(adapter, req, warnings)
    sample = req.get("sample_rows")
    if sample:
        sample_cols = [str(c) for c in (req.get("sample_columns") or [])]
        missing = [c for c in columns if c not in sample_cols]
        if missing:
            return {"ok": False, "code": "sample_missing_columns", "detail": ", ".join(missing[:20])}
        df = _frame(sample_cols, sample)[columns]
        from_user = True
    else:
        df = _frame(columns, [[0.0] * len(columns) for _ in range(3)])
        from_user = False
        warnings.append({"code": "sample_zeros", "params": {}})
    result: dict[str, Any] = {}
    try:
        result = _run(adapter, df, proba=True)
    except Blocked:
        raise
    except MemoryError:
        raise
    except Exception as exc:  # noqa: BLE001 - the model's own failure, reported by type
        if from_user:
            return {"ok": False, "code": "predict_failed", "detail": type(exc).__name__[:60]}
        warnings.append({"code": "sample_predict_failed", "params": {"error": type(exc).__name__[:60]}})
    installed = _versions()
    for lib, ver in (adapter.file_versions or {}).items():
        have = installed.get(lib)
        if lib != "pickle_protocol" and ver and have and str(ver).split(".")[:2] != str(have).split(".")[:2]:
            warnings.append({"code": "version_mismatch", "params": {"library": lib, "file": str(ver), "installed": have}})
    for note in getattr(adapter, "load_notes", []):
        warnings.append({"code": "load_warning", "params": {"text": note}})
    onnx: dict[str, Any] = {"status": "skipped"}
    if req.get("try_onnx") and result.get("pred") is not None:
        onnx = _try_onnx(adapter, df, result, work, int(limits.get("max_onnx_bytes", 64 * 1024 * 1024)))
    return {
        "ok": True,
        "framework": adapter.framework,
        "estimator": adapter.estimator,
        "task": adapter.task,
        "columns": columns,
        "dtypes": {c: str(df[c].dtype) for c in columns},
        "classes": adapter.classes,
        "has_proba": adapter.has_proba,
        "pred_kind": adapter.pred_kind,
        "versions": {"installed": installed, "file": adapter.file_versions},
        "sample": {"rows": len(df), "from_user": from_user, **{k: v[:5] for k, v in result.items()}},
        "warnings": warnings,
        "onnx": onnx,
    }


def serve(adapter: Adapter, max_rows: int) -> None:
    _say({"ok": True, "ready": True, "columns": adapter.columns})
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
            rows = req["rows"]
            if not isinstance(rows, list) or len(rows) > max_rows:
                _say({"ok": False, "code": "too_many_rows"})
                continue
            df = _frame([str(c) for c in req["columns"]], rows)
            _say({"ok": True, **_run(adapter, df, bool(req.get("proba")))})
        except Blocked as exc:
            _say({"ok": False, "code": exc.code, "detail": exc.what})
        except MemoryError:
            _say({"ok": False, "code": "out_of_memory"})
        except Exception as exc:  # noqa: BLE001 - the model's own error, reported by type and text
            _say({"ok": False, "code": "model_failed", "detail": f"{type(exc).__name__}: {str(exc)[:200]}"})


# ------------------------------------------------------------------ main
def main(argv: list[str]) -> int:
    path = argv[1]
    envelope = json.loads(sys.stdin.readline() or "{}")
    limits = envelope.get("limits", {})
    work = envelope["work"]
    if not _set_limits(limits):
        _say({"ok": False, "code": "sandbox_misconfigured", "detail": "limits"})
        return 0
    network = _isolate_network()
    os.chdir(work)
    modules = BASE_MODULES | frozenset(str(m) for m in envelope.get("modules", []) if m)
    guard = Guard(work, list(envelope.get("allow_read", [])), modules)
    # ``ctypes`` builds ``pythonapi`` from the running program at import (``dlopen(NULL)``, which
    # the hook refuses later). Imported first; a pickle still cannot name it (not allowlisted).
    import ctypes  # noqa: F401

    sys.addaudithook(guard)
    req = envelope.get("request", {})
    try:
        adapter = load(str(envelope.get("format", "")), path, guard)
        if envelope.get("mode") == "serve":
            serve(adapter, int(limits.get("max_rows", 10_000)))
            return 0
        result = do_inspect(adapter, req, work, limits)
        if result.get("ok"):
            result["network"] = network
    except Blocked as exc:
        result = {"ok": False, "code": exc.code, "detail": exc.what}
    except ModuleNotFoundError as exc:
        result = {"ok": False, "code": "missing_module", "detail": str(exc.name or "")[:80]}
    except MemoryError:
        result = {"ok": False, "code": "out_of_memory", "detail": ""}
    except Exception as exc:  # noqa: BLE001 - a corrupt or foreign file
        cause = exc.__cause__ or exc.__context__
        if isinstance(cause, Blocked):
            result = {"ok": False, "code": cause.code, "detail": cause.what}
        elif isinstance(cause, ModuleNotFoundError):
            result = {"ok": False, "code": "missing_module", "detail": str(cause.name or "")[:80]}
        else:
            result = {"ok": False, "code": "load_failed", "detail": type(exc).__name__[:60]}
    _say(result)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv))
    except MemoryError:
        sys.stdout.write(json.dumps({"ok": False, "code": "out_of_memory", "detail": ""}) + "\n")
        sys.exit(0)
