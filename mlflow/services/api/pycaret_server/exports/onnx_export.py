"""ONNX export of a fitted trial pipeline, verified against the pipeline itself.

``skl2onnx`` (+ ``onnx`` / ``onnxruntime``) are optional dependencies
(``pycaret-server[export]``), imported lazily here only.

The preprocessing is compiled by :mod:`pycaret_server.exports.onnx_graph` (it
walks the fitted engine pipeline and emits ONNX nodes per stage); only the final
estimator goes through ``skl2onnx``. Before the file is handed over, when
``onnxruntime`` is available, the graph is run on real rows of the run's own
data, with missing values and unseen categories injected, and compared with the
pipeline: probabilities within ``1e-4``, identical labels. A model that does
not match is refused with a coded 422 rather than exported wrong.

Models and stages that cannot be reproduced (XGBoost / LightGBM / CatBoost
without ``onnxmltools``, text features, quantile transforms, ensembles of
pipelines, clustering / anomaly / forecasting ...) raise
:class:`OnnxNotSupportedError` naming what to do instead.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from pycaret_server.exports.onnx_errors import (
    OnnxNotSupportedError,
    refuse_dependency,
    refuse_model,
    refuse_schema,
    refuse_step,
    refuse_task,
    refuse_unverified,
)

if TYPE_CHECKING:
    from pycaret_server.exports.common import ExportContext

__all__ = ["OnnxNotSupportedError", "onnx_feed", "render", "support"]

#: Tolerance on probabilities / regression values between the pipeline and the graph.
TOLERANCE = 1e-4

# Module-path prefixes whose estimators need a converter package that is not installed.
_NEEDS_CONVERTER: dict[str, str] = {
    "xgboost": "XGBoost",
    "lightgbm": "LightGBM",
    "catboost": "CatBoost",
}
# Estimators skl2onnx lists but cannot convert with the installed onnx (checked on the image).
_CONVERTER_BROKEN = ("HistGradientBoostingClassifier", "HistGradientBoostingRegressor")
_OTHER_TASKS = ("clustering", "anomaly", "time_series", "forecasting")


def _final_estimator(model: Any) -> Any:
    if hasattr(model, "steps") and model.steps:
        return model.steps[-1][1]
    return model


def _model_name(est: Any) -> str:
    return type(est).__name__


def _plain(pipeline: Any) -> tuple[Any, Any]:
    """``(plain pipeline, original labels or None)`` of a saved pipeline."""
    from pycaret.core.label_pipeline import without_labels

    labels = getattr(pipeline, "__dict__", {}).get("target_labels_")
    return without_labels(pipeline), labels


def _check_estimator(est: Any) -> None:
    root = type(est).__module__.split(".")[0]
    if root in _NEEDS_CONVERTER:
        raise refuse_model(
            _model_name(est),
            f"{_NEEDS_CONVERTER[root]} needs a converter package not installed here",
        )
    if type(est).__name__ in _CONVERTER_BROKEN:
        raise refuse_model(_model_name(est), "its converter fails with the installed onnx")
    if root in ("pyod", "sktime"):
        raise refuse_model(_model_name(est), "no ONNX converter exists for this family")
    from sklearn.base import is_classifier, is_regressor

    if not (is_classifier(est) or is_regressor(est)):
        raise refuse_model(_model_name(est), "only classifiers and regressors are exported")
    try:
        from skl2onnx._supported_operators import sklearn_operator_name_map
    except Exception:  # noqa: BLE001
        return
    if type(est) not in sklearn_operator_name_map:
        raise refuse_model(_model_name(est), "no ONNX converter for this estimator")


def _resolve_inputs(ctx: ExportContext) -> list[tuple[str, str]]:
    from pycaret_server.exports.onnx_graph import sanitize_inputs

    if not ctx.columns:
        raise refuse_schema()
    return sanitize_inputs(ctx.columns)


def _is_tree_based(est: Any) -> bool:
    """Tree models compare float32 features (as scikit-learn does); others keep float64."""
    module = type(est).__module__
    return module.startswith(("sklearn.tree", "sklearn.ensemble"))


def _compile(ctx: ExportContext, double: bool = False) -> tuple[Any, list[Any], Any]:
    """Compile the preprocessing; returns ``(builder, feature columns, estimator)``.

    The builder ends with a node producing ``pc_features`` (``[N, F]``, double
    or float).
    """
    from pycaret_server.exports.onnx_graph import Builder, Compiler

    task = (ctx.task or "").lower()
    if task in _OTHER_TASKS:
        raise refuse_task(task)
    pipeline, _labels = _plain(ctx.pipeline)
    est = _final_estimator(pipeline)
    _check_estimator(est)
    steps = list(pipeline.steps[:-1]) if hasattr(pipeline, "steps") else []
    inputs = _resolve_inputs(ctx)

    from pycaret_server.exports.onnx_graph import MISSING_TOKENS

    known: set[str] = set()
    for tokens in (MISSING_TOKENS, None):
        builder = Builder()
        use = tokens if tokens is not None else tuple(t for t in MISSING_TOKENS if t not in known)
        comp = Compiler(builder, use)
        in_cols = comp.input_cols([(n, f"__in_{i}__", k) for i, (n, k) in enumerate(inputs)])
        cols = comp.run(steps, in_cols)
        known = set(comp.known)
    bad = [c.name for c in cols if c.kind != "num"]
    if bad:
        raise refuse_step("Automatic preparation", f"columns {bad} are still text at the model")
    if not cols:
        raise refuse_step("Automatic preparation", "no column is left for the model")
    n_expected = getattr(est, "n_features_in_", len(cols))
    if n_expected != len(cols):
        raise refuse_model(_model_name(est), "the compiled features do not match the model")
    matrix = builder.stack(cols)
    from onnx import TensorProto as TP
    from onnx import helper as oh

    builder.nodes.append(
        oh.make_node(
            "Cast",
            [matrix],
            ["pc_features"],
            name="pc_features_cast",
            to=TP.DOUBLE if double else TP.FLOAT,
        )
    )
    return builder, cols, est


def _refuse_images(ctx: ExportContext) -> None:
    """An image classifier's features are photo embeddings, not photos."""
    if any(c.get("name") == "image_sha256" for c in ctx.columns or []):
        raise OnnxNotSupportedError(
            "ONNX export of an image classifier is not available yet: the model takes "
            "photo embeddings, not photos. Use the prediction endpoint, which takes images.",
            code="onnx_images_not_supported",
        )


def _refuse_texts(ctx: ExportContext) -> None:
    """A text classifier's features are sentence embeddings, not text."""
    names = {c.get("name") for c in ctx.columns or []}
    if "source_row" in names and "emb_0" in names:
        raise OnnxNotSupportedError(
            "ONNX export of a text classifier is not available yet: the model takes "
            "text embeddings, not text. Use the prediction endpoint, which takes text.",
            code="onnx_texts_not_supported",
        )


def support(ctx: ExportContext) -> None:
    """Raise :class:`OnnxNotSupportedError` when this trial cannot be exported (cheap).

    Compiles the preprocessing and checks the estimator, without converting the
    estimator or running the graph.
    """
    _refuse_images(ctx)
    _refuse_texts(ctx)
    try:
        import onnx  # noqa: F401
        import skl2onnx  # noqa: F401
    except ImportError as exc:  # pragma: no cover - depends on the optional extra
        raise refuse_dependency() from exc
    _compile(ctx)


def _label_array(labels: Any) -> Any:
    import numpy as np

    arr = np.asarray(labels)
    if arr.dtype.kind in "iu":
        return arr.astype(np.int64)
    if arr.dtype.kind == "b":
        return arr.astype(bool)
    if arr.dtype.kind == "f":
        return arr.astype(np.float64)
    return np.asarray([str(v) for v in arr], dtype=object)


def _convert_estimator(est: Any, n_features: int, double: bool = False) -> Any:
    from skl2onnx import convert_sklearn, get_latest_tested_opset_version
    from skl2onnx.common.data_types import DoubleTensorType, FloatTensorType
    from sklearn.base import is_classifier

    target = max(int(get_latest_tested_opset_version()), 20)
    initial = [
        (
            "pc_features",
            (DoubleTensorType if double else FloatTensorType)([None, n_features]),
        )
    ]
    # Plain arrays for the probabilities (no ZipMap); a few converters know no such option.
    attempts: list[dict[int, dict[str, bool]] | None] = (
        [{id(est): {"zipmap": False}}, None] if is_classifier(est) else [None]
    )
    failure: Exception | None = None
    for options in attempts:
        try:
            return convert_sklearn(est, initial_types=initial, options=options, target_opset=target)
        except Exception as exc:  # noqa: BLE001 - best effort; report, never crash
            failure = exc
    assert failure is not None
    raise refuse_model(
        _model_name(est), f"the converter rejected it: {type(failure).__name__}: {failure}"[:300]
    ) from failure


def _all_names(graph: Any) -> set[str]:
    names: set[str] = set()
    for t in (*graph.input, *graph.output, *graph.value_info):
        names.add(t.name)
    for i in graph.initializer:
        names.add(i.name)
    for n in graph.node:
        names.update(n.input)
        names.update(n.output)
        names.add(n.name)
        for a in n.attribute:
            if a.g.node or a.g.input:
                names |= _all_names(a.g)
            for g in a.graphs:
                names |= _all_names(g)
    return names


def _rename(graph: Any, old: str, new: str) -> None:
    for n in graph.node:
        for i, v in enumerate(n.input):
            if v == old:
                n.input[i] = new
        for i, v in enumerate(n.output):
            if v == old:
                n.output[i] = new


def _build_model(ctx: ExportContext, double: bool = False) -> bytes:
    import onnx
    from onnx import TensorProto as TP
    from onnx import helper as oh
    from onnx import numpy_helper as onh

    pipeline, labels = _plain(ctx.pipeline)
    builder, cols, est = _compile(ctx, double)
    est_model = _convert_estimator(est, len(cols), double)
    g = est_model.graph
    taken = _all_names(g)

    inputs = _resolve_inputs(ctx)
    infos = []
    rename_in: dict[str, str] = {}
    used: set[str] = set()
    for i, (name, kind) in enumerate(inputs):
        final = name
        while final in taken or final in used or final.startswith("pc_"):
            final = f"{final}_in"
        used.add(final)
        rename_in[f"__in_{i}__"] = final
        elem = TP.DOUBLE if kind == "num" else TP.STRING
        infos.append(oh.make_tensor_value_info(final, elem, [None, 1]))
    for node in builder.nodes:
        for j, v in enumerate(node.input):
            if v in rename_in:
                node.input[j] = rename_in[v]

    nodes = [*builder.nodes, *g.node]
    inits = [*builder.inits, *g.initializer]
    outputs = list(g.output)

    from sklearn.base import is_classifier

    if is_classifier(est):
        label_name = outputs[0].name
        _rename(g, label_name, "pc_est_label")
        arr = _label_array(labels) if labels is not None else None
        if arr is not None:
            import numpy as np

            classes = np.asarray(getattr(est, "classes_", []))
            if len(classes) != len(arr) or not np.array_equal(
                classes.astype(np.int64), np.arange(len(arr))
            ):
                raise refuse_model(_model_name(est), "the class codes do not match the labels")
            table = onh.from_array(arr, "pc_labels")
            inits.append(table)
            nodes.append(
                oh.make_node("Gather", ["pc_labels", "pc_est_label"], [label_name], axis=0)
            )
            elem = table.data_type
            outputs[0] = oh.make_tensor_value_info(label_name, elem, [None])
        else:
            nodes.append(oh.make_node("Identity", ["pc_est_label"], [label_name]))

    opsets: dict[str, int] = {}
    for o in est_model.opset_import:
        opsets[o.domain] = o.version
    opsets[""] = max(opsets.get("", 0), 20)
    opsets["ai.onnx.ml"] = max(opsets.get("ai.onnx.ml", 0), 2)
    graph = oh.make_graph(
        nodes,
        "pycaret_pipeline",
        infos,
        outputs,
        initializer=inits,
        value_info=list(g.value_info),
    )
    model = oh.make_model(
        graph,
        opset_imports=[oh.make_opsetid(d, v) for d, v in opsets.items()],
        producer_name="pycaret-control-plane",
    )
    model.ir_version = max(est_model.ir_version, 10)  # opset 20 needs IR 9+
    for key, value in (
        ("pycaret.missing_number", "NaN"),
        ("pycaret.missing_text", "empty string"),
        ("pycaret.dates", "ISO-8601 text, YYYY-MM-DD[ HH:MM[:SS]]"),
        ("pycaret.model", _model_name(est)),
    ):
        entry = model.metadata_props.add()
        entry.key, entry.value = key, value
    onnx.checker.check_model(model)
    del pipeline
    return model.SerializeToString()


# ------------------------------------------------------------ feeding & checking


def onnx_feed(session: Any, frame: Any) -> dict[str, Any]:
    """The ``InferenceSession.run`` feed for ``frame``: one ``[N, 1]`` tensor per column.

    Columns match the graph inputs by position. Numbers go in as ``float64``
    (a missing one is NaN); text goes in as strings (a missing one is the
    empty string); dates go in as ISO-8601 text.
    """
    import numpy as np
    import pandas as pd

    inputs = session.get_inputs()
    if len(inputs) != frame.shape[1]:
        raise ValueError(
            f"graph takes {len(inputs)} inputs, the frame has {frame.shape[1]} columns"
        )
    feed: dict[str, Any] = {}
    for inp, name in zip(inputs, frame.columns, strict=True):
        col = frame[name]
        if "string" in inp.type:
            if pd.api.types.is_datetime64_any_dtype(col):
                text = col.dt.strftime("%Y-%m-%d %H:%M:%S")
            else:
                text = col
            values = np.array(
                ["" if pd.isna(v) else str(v) for v in text.to_numpy(dtype=object)], dtype=object
            )
            feed[inp.name] = values.reshape(-1, 1)
        else:
            feed[inp.name] = (
                pd.to_numeric(col, errors="coerce").to_numpy(dtype=np.float64).reshape(-1, 1)
            )
    return feed


def _variants(frame: Any) -> list[tuple[str, Any]]:
    """Real rows, the same rows with gaps, and with unseen categories."""
    import numpy as np
    import pandas as pd

    base = frame.sample(n=min(len(frame), 200), random_state=0).reset_index(drop=True)
    rng = np.random.default_rng(7)
    gaps = base.copy()
    unseen = base.copy()
    for col in base.columns:
        hit = rng.random(len(base)) < 0.15
        if pd.api.types.is_numeric_dtype(base[col]) and not pd.api.types.is_bool_dtype(base[col]):
            gaps[col] = gaps[col].astype(float).mask(hit)
        elif not pd.api.types.is_bool_dtype(base[col]):
            # A gap looks like the gaps the data had: scikit-learn encoders tell None from NaN.
            marker = None if any(v is None for v in frame[col]) else np.nan
            gaps[col] = gaps[col].astype(object).mask(hit, marker)
            if base[col].dtype == object and not _looks_like_date(base[col]):
                unseen[col] = unseen[col].astype(object).mask(hit, "zz_unseen_zz")
    return [("rows", base), ("gaps", gaps), ("unseen", unseen)]


def _looks_like_date(s: Any) -> bool:
    import pandas as pd

    sample = s.dropna().astype(str).head(20)
    if sample.empty:
        return False
    return bool(
        sample.str.match(r"^\d{4}-\d{2}-\d{2}").all()
    ) or pd.api.types.is_datetime64_any_dtype(s)


def verify(ctx: ExportContext, onnx_bytes: bytes) -> None:
    """Run the graph on the run's own rows and compare it with the pipeline.

    A no-op when ``onnxruntime`` or the rows are unavailable. Raises
    :class:`OnnxNotSupportedError` (``onnx_not_verified``) on any disagreement.
    """
    frame = getattr(ctx, "frame", None)
    if frame is None or len(frame) == 0:
        return
    try:
        import onnxruntime as ort
    except ImportError:  # pragma: no cover - optional
        return
    import numpy as np
    from sklearn.base import is_classifier

    session = ort.InferenceSession(onnx_bytes, providers=["CPUExecutionProvider"])
    names = [c["name"] for c in ctx.columns]
    frame = frame[[n for n in names if n in frame.columns]]
    if list(frame.columns) != names:
        return
    classifier = is_classifier(_final_estimator(_plain(ctx.pipeline)[0]))
    for label, rows in _variants(frame):
        try:
            expected = np.asarray(ctx.pipeline.predict(rows))
            proba = (
                np.asarray(ctx.pipeline.predict_proba(rows), dtype=np.float64)
                if classifier and hasattr(ctx.pipeline, "predict_proba")
                else None
            )
        except Exception:  # noqa: BLE001 - the pipeline itself refuses these rows: nothing to compare
            if label == "rows":
                return
            continue
        got = session.run(None, onnx_feed(session, rows))
        pred = np.asarray(got[0]).ravel()
        if classifier:
            if not np.array_equal(expected.astype(str), pred.astype(str)):
                bad = int(np.sum(expected.astype(str) != pred.astype(str)))
                raise refuse_unverified(f"{bad} of {len(rows)} labels differ ({label})")
            if proba is not None and len(got) > 1:
                diff = float(np.max(np.abs(proba - np.asarray(got[1], dtype=np.float64))))
                if not diff <= TOLERANCE:
                    raise refuse_unverified(f"probabilities differ by {diff:.2e} ({label})")
        else:
            exp = expected.astype(np.float64).ravel()
            if not np.allclose(exp, pred.astype(np.float64), rtol=TOLERANCE, atol=TOLERANCE):
                diff = float(np.max(np.abs(exp - pred)))
                raise refuse_unverified(f"values differ by {diff:.2e} ({label})")


def render(ctx: ExportContext) -> bytes:
    """Convert ``ctx.pipeline`` to ONNX bytes, or raise :class:`OnnxNotSupportedError`."""
    _refuse_images(ctx)
    _refuse_texts(ctx)
    try:
        import onnx  # noqa: F401
        import skl2onnx  # noqa: F401
    except ImportError as exc:  # pragma: no cover - depends on the optional extra
        raise refuse_dependency() from exc
    est = _final_estimator(_plain(ctx.pipeline)[0])
    # Tree models split on float32 values like scikit-learn; the others run in float64
    # when their converter produces a graph onnxruntime accepts.
    modes = [False] if _is_tree_based(est) else [True, False]
    failure: OnnxNotSupportedError | None = None
    for double in modes:
        try:
            data = _build_model(ctx, double)
            _check_loads(data, est)
        except OnnxNotSupportedError as exc:
            failure = exc
            continue
        verify(ctx, data)
        return data
    assert failure is not None
    raise failure


def _check_loads(data: bytes, est: Any) -> None:
    """The graph must load in onnxruntime (some converters emit types it rejects)."""
    try:
        import onnxruntime as ort
    except ImportError:  # pragma: no cover - optional
        return
    try:
        ort.InferenceSession(data, providers=["CPUExecutionProvider"])
    except Exception as exc:  # noqa: BLE001
        raise refuse_model(
            _model_name(est), f"onnxruntime rejects the graph: {type(exc).__name__}: {exc}"[:300]
        ) from exc
