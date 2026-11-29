"""TEMPORARY diagnostic (removed before the end)."""

from __future__ import annotations

import pytest

pytest.importorskip("skl2onnx")


def test_diag() -> None:
    import test_onnx_pipelines as T
    from pycaret_server.exports.onnx_export import render

    lines: list[str] = []
    X, y_cls, y_reg = T._synthetic()  # noqa: N806
    for name, task in (
        ("HistGradientBoostingClassifier", "classification"),
        ("SGDClassifier", "classification"),
        ("HistGradientBoostingRegressor", "regression"),
    ):
        try:
            y = y_cls if task == "classification" else y_reg
            pipe = T._fit(T._USE_CASE_LIKE, X, y, T._make_model(name))
            blob = render(T._ctx(pipe, X, task))
            T._assert_same(pipe, blob, X, name)
            lines.append(f"{name}: ok")
        except BaseException as exc:  # noqa: BLE001
            lines.append(f"{name}: {type(exc).__name__} {getattr(exc, 'params', '')} {str(exc)[:400]}")
    assert False, "\n" + "\n".join(lines)
