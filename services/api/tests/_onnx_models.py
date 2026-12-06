"""Small hand-built ONNX models for the sandbox tests (good ones and crafted bad ones)."""

from __future__ import annotations

from typing import Any

import numpy as np
from onnx import GraphProto, ModelProto, TensorProto, helper, numpy_helper


def make_model(
    nodes: list[Any],
    inputs: list[Any],
    outputs: list[Any],
    inits: list[Any] | None = None,
    *,
    opsets: list[tuple[str, int]] | None = None,
) -> ModelProto:
    graph = helper.make_graph(nodes, "g", inputs, outputs, inits or [])
    model = helper.make_model(
        graph, opset_imports=[helper.make_opsetid(d, v) for d, v in (opsets or [("", 13)])]
    )
    model.ir_version = 8
    return model


def f32_input(name: str = "x", dims: list[Any] | None = None) -> Any:
    return helper.make_tensor_value_info(name, TensorProto.FLOAT, dims or [None, 3])


def f32_output(name: str = "y", dims: list[Any] | None = None) -> Any:
    return helper.make_tensor_value_info(name, TensorProto.FLOAT, dims or [None, 2])


def linear_model() -> ModelProto:
    """y = x @ W + b with W of shape 3x2: rows in, two columns out."""
    w = numpy_helper.from_array(np.array([[1, 0], [0, 1], [1, 1]], dtype=np.float32), "W")
    b = numpy_helper.from_array(np.array([0.5, -0.5], dtype=np.float32), "b")
    return make_model(
        [
            helper.make_node("MatMul", ["x", "W"], ["m"]),
            helper.make_node("Add", ["m", "b"], ["y"]),
        ],
        [f32_input()],
        [f32_output()],
        [w, b],
    )


def external_tensor(name: str = "ext") -> TensorProto:
    t = TensorProto()
    t.name = name
    t.data_type = TensorProto.FLOAT
    t.dims.extend([2])
    t.data_location = TensorProto.EXTERNAL
    entry = t.external_data.add()
    entry.key = "location"
    entry.value = "/etc/passwd"
    return t


def with_graph_attr(node: Any, name: str, graph: GraphProto) -> Any:
    node.attribute.append(helper.make_attribute(name, graph))
    return node


def body_with_external() -> GraphProto:
    return helper.make_graph(
        [helper.make_node("Identity", ["a"], ["b"])],
        "body",
        [helper.make_tensor_value_info("a", TensorProto.FLOAT, [1])],
        [helper.make_tensor_value_info("b", TensorProto.FLOAT, [1])],
        [external_tensor()],
    )


def simple_body() -> GraphProto:
    return helper.make_graph(
        [helper.make_node("Identity", ["a"], ["b"])],
        "body",
        [helper.make_tensor_value_info("a", TensorProto.FLOAT, [1])],
        [helper.make_tensor_value_info("b", TensorProto.FLOAT, [1])],
    )
