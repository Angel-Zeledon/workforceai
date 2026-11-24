"""TEMPORARY probe of the runtime (removed before the final commit)."""
from __future__ import annotations

import importlib

import numpy as np
import pytest


def test_probe() -> None:
    out: list[str] = []
    for m in ("onnx", "onnxruntime", "skl2onnx", "sklearn", "numpy", "pandas", "xgboost",
              "lightgbm", "catboost", "onnxmltools", "scipy"):
        try:
            out.append(f"{m}={importlib.import_module(m).__version__}")
        except Exception as e:  # noqa: BLE001
            out.append(f"{m}=MISSING({type(e).__name__})")
    pytest.importorskip("onnxruntime")
    import onnx
    import onnxruntime as ort
    from onnx import TensorProto as T
    from onnx import helper as h

    out.append(f"opset={onnx.defs.onnx_opset_version()} ir={onnx.IR_VERSION} ml={onnx.defs.onnx_opset_version()}")

    def run(name, nodes, ins, outs, feeds, opset=20, ml=3):
        try:
            g = h.make_graph(nodes, "g", ins, outs)
            m = h.make_model(g, opset_imports=[h.make_opsetid("", opset), h.make_opsetid("ai.onnx.ml", ml)])
            m.ir_version = 9
            s = ort.InferenceSession(m.SerializeToString(), providers=["CPUExecutionProvider"])
            r = s.run(None, feeds)
            out.append(f"{name}: {[np.asarray(x).ravel().tolist()[:6] for x in r]}")
        except Exception as e:  # noqa: BLE001
            out.append(f"{name}: FAIL {str(e)[:110]!r}")

    S = np.array([["2025-05-26"], ["05"], [""], ["nan"], ["abc"]], dtype=object)
    xs = h.make_tensor_value_info("x", T.STRING, [None, 1])
    run("cast_str_float", [h.make_node("Cast", ["x"], ["y"], to=T.DOUBLE)], [xs],
        [h.make_tensor_value_info("y", T.DOUBLE, None)], {"x": np.array([["05"], ["nan"], ["7.5"]], dtype=object)})
    run("cast_empty", [h.make_node("Cast", ["x"], ["y"], to=T.DOUBLE)], [xs],
        [h.make_tensor_value_info("y", T.DOUBLE, None)], {"x": np.array([[""]], dtype=object)})
    run("cast_abc", [h.make_node("Cast", ["x"], ["y"], to=T.DOUBLE)], [xs],
        [h.make_tensor_value_info("y", T.DOUBLE, None)], {"x": np.array([["abc"]], dtype=object)})
    run("labelenc_s2i", [h.make_node("LabelEncoder", ["x"], ["y"], domain="ai.onnx.ml",
        keys_strings=["a", "b"], values_int64s=[0, 1], default_int64=-1)], [xs],
        [h.make_tensor_value_info("y", T.INT64, None)], {"x": np.array([["a"], ["b"], ["zz"], [""]], dtype=object)})
    run("equal_str", [h.make_node("Equal", ["x", "c"], ["y"])], [xs],
        [h.make_tensor_value_info("y", T.BOOL, None)], {"x": np.array([["a"], [""]], dtype=object)}) if False else None
    c = h.make_tensor("c", T.STRING, [1], [b""])
    run("equal_str", [h.make_node("Constant", [], ["c"], value=c), h.make_node("Equal", ["x", "c"], ["y"])], [xs],
        [h.make_tensor_value_info("y", T.BOOL, None)], {"x": np.array([["a"], [""]], dtype=object)})
    c2 = h.make_tensor("c2", T.STRING, [1], [b"fill"])
    run("where_str", [h.make_node("Constant", [], ["c"], value=c), h.make_node("Constant", [], ["c2"], value=c2),
        h.make_node("Equal", ["x", "c"], ["m"]), h.make_node("Where", ["m", "c2", "x"], ["y"])], [xs],
        [h.make_tensor_value_info("y", T.STRING, None)], {"x": np.array([["a"], [""]], dtype=object)})
    run("stringsplit", [h.make_node("StringSplit", ["x"], ["y", "z"], delimiter="-")], [xs],
        [h.make_tensor_value_info("y", T.STRING, None), h.make_tensor_value_info("z", T.INT64, None)],
        {"x": np.array([["2025-05-26"], ["2025-05-26 14:08:00"], [""]], dtype=object)})
    xd = h.make_tensor_value_info("x", T.DOUBLE, [None, 1])
    nanc = h.make_tensor("n", T.DOUBLE, [1], [1.0])
    run("minmax_nan", [h.make_node("Constant", [], ["n"], value=nanc), h.make_node("Min", ["x", "n"], ["a"]),
        h.make_node("Max", ["a", "n"], ["y"])], [xd], [h.make_tensor_value_info("y", T.DOUBLE, None)],
        {"x": np.array([[np.nan], [5.0], [-2.0]])})
    run("mod_floor", [h.make_node("Constant", [], ["n"], value=nanc), h.make_node("Mod", ["x", "n"], ["a"], fmod=1),
        h.make_node("Floor", ["x"], ["b"]), h.make_node("Pow", ["x", "n"], ["p"]), h.make_node("Sin", ["x"], ["s"]),
        h.make_node("IsNaN", ["x"], ["i"])], [xd],
        [h.make_tensor_value_info("a", T.DOUBLE, None), h.make_tensor_value_info("b", T.DOUBLE, None),
         h.make_tensor_value_info("p", T.DOUBLE, None), h.make_tensor_value_info("s", T.DOUBLE, None),
         h.make_tensor_value_info("i", T.BOOL, None)], {"x": np.array([[7.5], [-1.5]])})
    # skl2onnx converter inventory
    try:
        from skl2onnx import supported_converters
        names = set(supported_converters())
        out.append("conv=" + ",".join(sorted(n for n in names if any(k in n for k in (
            "XGB", "LGBM", "HistGradient", "KNeighbors", "MLP", "Voting", "Stacking", "Calibrated", "Bagging",
            "ExtraTrees", "AdaBoost", "SVC", "NuSVC", "LinearSVC", "Ridge", "SGD", "Perceptron", "Quadratic",
            "Linear", "Gaussian", "Bernoulli", "Multinomial", "Complement", "Lars", "PassiveAggressive",
            "Elastic", "Lasso", "Huber", "Theil", "RANSAC", "Bayesian", "Decision", "Dummy")))))
    except Exception as e:  # noqa: BLE001
        out.append(f"conv FAIL {e}")
    assert False, "\n" + "\n".join(out)
