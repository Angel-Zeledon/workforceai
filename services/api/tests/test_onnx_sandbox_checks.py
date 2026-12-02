"""Static checks of the ONNX sandbox, on hand-crafted good and malicious models."""

from __future__ import annotations

import numpy as np
import pytest

pytest.importorskip("onnx")

from _onnx_models import (  # noqa: E402
    body_with_external,
    external_tensor,
    f32_input,
    f32_output,
    linear_model,
    make_model,
    simple_body,
    with_graph_attr,
)
from onnx import AttributeProto, SparseTensorProto, TensorProto, helper, numpy_helper  # noqa: E402

from pycaret_server.onnx_sandbox.child import Reject, static_check  # noqa: E402


def code_of(model, limits=None) -> str:
    with pytest.raises(Reject) as info:
        static_check(model.SerializeToString(), limits)
    return info.value.code


def test_a_plain_linear_model_passes():
    stats = static_check(linear_model().SerializeToString())
    assert stats["nodes"] == 2
    assert stats["ops"] == ["Add", "MatMul"]


def test_garbage_and_empty_graphs_are_refused():
    with pytest.raises(Reject) as info:
        static_check(b"\xff\xff\xff not a protobuf \x00\x01")
    assert info.value.code == "not_onnx"
    assert code_of(make_model([], [f32_input()], [f32_output()])) == "empty_graph"


def test_external_data_in_an_initializer_is_refused():
    m = make_model(
        [helper.make_node("Add", ["x", "ext"], ["y"])],
        [f32_input("x", [None, 2])],
        [f32_output("y", [None, 2])],
        [external_tensor("ext")],
    )
    assert code_of(m) == "external_data"


def test_external_data_inside_a_subgraph_is_refused_even_on_an_allowed_operator():
    node = with_graph_attr(helper.make_node("Identity", ["x"], ["y"]), "sneaky", body_with_external())
    assert code_of(make_model([node], [f32_input()], [f32_output()])) == "external_data"


def test_external_data_inside_a_loop_body_is_reported_as_external_not_as_loop():
    loop = with_graph_attr(
        helper.make_node("Loop", ["", "", "x"], ["y"]), "body", body_with_external()
    )
    assert code_of(make_model([loop], [f32_input()], [f32_output()])) == "external_data"


def test_external_data_in_a_constant_attribute_tensor_is_refused():
    node = helper.make_node("Constant", [], ["c"], value=external_tensor("c"))
    m = make_model([node, helper.make_node("Identity", ["c"], ["y"])], [], [f32_output("y", [2])])
    assert code_of(m) == "external_data"


def test_external_data_in_a_sparse_constant_is_refused():
    sp = SparseTensorProto()
    sp.values.CopyFrom(external_tensor("v"))
    sp.indices.CopyFrom(numpy_helper.from_array(np.array([0], dtype=np.int64), "i"))
    sp.dims.extend([2])
    node = helper.make_node("Constant", [], ["c"])
    attr = AttributeProto()
    attr.name = "sparse_value"
    attr.type = AttributeProto.SPARSE_TENSOR
    attr.sparse_tensor.CopyFrom(sp)
    node.attribute.append(attr)
    m = make_model([node], [], [f32_output("c", [2])])
    assert code_of(m) == "external_data"


@pytest.mark.parametrize("op", ["Loop", "Scan", "If"])
def test_control_flow_operators_are_refused(op):
    node = with_graph_attr(helper.make_node(op, ["x"], ["y"]), "body", simple_body())
    m = make_model([node], [f32_input()], [f32_output()])
    with pytest.raises(Reject) as info:
        static_check(m.SerializeToString())
    assert (info.value.code, info.value.detail) == ("op_not_allowed", op)


def test_a_huge_constant_of_shape_is_refused_by_operator():
    shape = numpy_helper.from_array(np.array([100_000, 100_000], dtype=np.int64), "shape")
    m = make_model(
        [helper.make_node("ConstantOfShape", ["shape"], ["y"])],
        [],
        [f32_output("y", [None, None])],
        [shape],
    )
    with pytest.raises(Reject) as info:
        static_check(m.SerializeToString())
    assert (info.value.code, info.value.detail) == ("op_not_allowed", "ConstantOfShape")


def test_a_tensor_declared_far_bigger_than_the_cap_is_refused_without_its_data():
    big = TensorProto()
    big.name = "big"
    big.data_type = TensorProto.FLOAT
    big.dims.extend([100_000, 100_000])  # 10 billion values, no bytes stored
    m = make_model(
        [helper.make_node("Add", ["x", "big"], ["y"])],
        [f32_input("x", [None, 2])],
        [f32_output("y", [None, 2])],
        [big],
    )
    assert code_of(m) == "tensor_too_large"


def test_total_initializer_cap_counts_every_tensor():
    a = numpy_helper.from_array(np.zeros((10, 10), dtype=np.float32), "a")
    b = numpy_helper.from_array(np.zeros((10, 10), dtype=np.float32), "b")
    m = make_model(
        [helper.make_node("Add", ["a", "b"], ["y"])], [], [f32_output("y", [10, 10])], [a, b]
    )
    assert code_of(m, {"max_total_elements": 150}) == "tensor_too_large"
    assert static_check(m.SerializeToString(), {"max_total_elements": 250})["nodes"] == 1


def test_custom_domain_node_and_custom_opset_are_refused():
    node = helper.make_node("Evil", ["x"], ["y"], domain="com.attacker")
    m = make_model(
        [node], [f32_input()], [f32_output()], opsets=[("", 13), ("com.attacker", 1)]
    )
    assert code_of(m) == "custom_domain"
    sneaky = make_model(
        [helper.make_node("Identity", ["x"], ["y"], domain="com.attacker")],
        [f32_input()],
        [f32_output()],
    )
    assert code_of(sneaky) == "custom_domain"


def test_local_functions_are_refused():
    m = linear_model()
    m.functions.add().name = "f"
    assert code_of(m) == "functions"


def test_operators_outside_the_allowlist_are_refused():
    for op in ("Tile", "Expand", "Range", "NonMaxSuppression", "Resize"):
        m = make_model([helper.make_node(op, ["x"], ["y"])], [f32_input()], [f32_output()])
        assert code_of(m) == "op_not_allowed", op


def test_a_graph_attribute_on_an_allowed_operator_is_a_subgraph():
    node = with_graph_attr(helper.make_node("Identity", ["x"], ["y"]), "g", simple_body())
    assert code_of(make_model([node], [f32_input()], [f32_output()])) == "subgraph"


def test_node_count_cap():
    nodes = [helper.make_node("Identity", [f"t{i}"], [f"t{i + 1}"]) for i in range(5)]
    m = make_model(nodes, [f32_input("t0")], [f32_output("t5")])
    assert code_of(m, {"max_nodes": 3}) == "too_many_nodes"
    assert static_check(m.SerializeToString(), {"max_nodes": 5})["nodes"] == 5


def test_only_the_row_dimension_may_be_dynamic():
    ok = make_model(
        [helper.make_node("Identity", ["x"], ["y"])],
        [f32_input("x", ["rows", 3])],
        [f32_output("y", ["rows", 3])],
    )
    assert static_check(ok.SerializeToString())["nodes"] == 1
    bad = make_model(
        [helper.make_node("Identity", ["x"], ["y"])],
        [f32_input("x", [None, "cols"])],
        [f32_output("y", [None, "cols"])],
    )
    assert code_of(bad) == "dynamic_shape"
    no_shape = make_model(
        [helper.make_node("Identity", ["x"], ["y"])],
        [helper.make_empty_tensor_value_info("x")],
        [f32_output("y", [None, 3])],
    )
    assert code_of(no_shape) in ("dynamic_shape", "input_type")


def test_declared_dimensions_are_capped():
    m = make_model(
        [helper.make_node("Identity", ["x"], ["y"])],
        [f32_input("x", [None, 10**9])],
        [f32_output("y", [None, 10**9])],
    )
    assert code_of(m) == "dim_too_large"
