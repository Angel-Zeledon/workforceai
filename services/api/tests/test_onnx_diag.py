"""TEMPORARY diagnostic: one compact line per distinct failure (removed before the end)."""

from __future__ import annotations

import traceback

import pytest

pytest.importorskip("skl2onnx")


def test_diag() -> None:
    import test_onnx_pipelines as T

    groups: dict[str, list[str]] = {}

    def record(name: str, exc: BaseException) -> None:
        tb = traceback.extract_tb(exc.__traceback__)
        where = ""
        for fr in reversed(tb):
            if "pycaret" in fr.filename and "test_" not in fr.filename:
                where = f"{fr.filename.split('pycaret_server')[-1].split('pycaret')[-1]}:{fr.lineno}"
                break
        key = f"{type(exc).__name__}: {str(exc)[:170]!r} @{where}"
        groups.setdefault(key, []).append(name)

    X, y_cls, y_reg = T._synthetic()  # noqa: N806
    from pycaret_server.exports.onnx_export import render

    for case in ("no_steps", "one_hot", "standard", "date_extraction", "chain"):
        try:
            pipe = T._fit(T.STEP_CASES[case], X, y_cls, T._classifier())
            blob = render(T._ctx(pipe, X, "classification"))
            T._assert_same(pipe, blob, X, case)
        except BaseException as exc:  # noqa: BLE001
            record(case, exc)
    for name in ("RandomForestClassifier", "KNeighborsClassifier", "LinearDiscriminantAnalysis"):
        try:
            pipe = T._fit(T._USE_CASE_LIKE, X, y_cls, T._make_model(name))
            T._assert_same(pipe, render(T._ctx(pipe, X, "classification")), X, name)
        except BaseException as exc:  # noqa: BLE001
            record(name, exc)
    for name in ("LinearRegression", "RandomForestRegressor"):
        try:
            pipe = T._fit(T._USE_CASE_LIKE, X, y_reg, T._make_model(name))
            T._assert_same(pipe, render(T._ctx(pipe, X, "regression")), X, name)
        except BaseException as exc:  # noqa: BLE001
            record(name, exc)
    lines = [f"{k} <- {','.join(v)}" for k, v in groups.items()]
    assert not lines, "\n" + "\n".join(lines[:22])
