"""TEMPORARY diagnostic (removed before the end)."""

from __future__ import annotations

import traceback

import pytest

pytest.importorskip("skl2onnx")


def test_diag() -> None:
    import test_onnx_pipelines as T
    from pycaret_server.exports.onnx_export import render

    groups: dict[str, list[str]] = {}

    def record(name: str, exc: BaseException) -> None:
        tb = traceback.extract_tb(exc.__traceback__)
        where = ""
        for fr in reversed(tb):
            if "pycaret_server" in fr.filename:
                where = f"{fr.filename.split('pycaret_server')[-1]}:{fr.lineno}"
                break
        msg = str(exc).replace("\n", " ")[:230]
        groups.setdefault(f"{type(exc).__name__}: {msg!r} @{where}", []).append(name)

    X, y_cls, y_reg = T._synthetic()  # noqa: N806
    for case, task in (
        ("binary", "classification"),
        ("ordinal", "classification"),
        ("cyclical", "classification"),
        ("date_extraction", "regression"),
    ):
        try:
            y = y_cls if task == "classification" else y_reg
            model = T._classifier() if task == "classification" else T._regressor()
            pipe = T._fit(T.STEP_CASES[case], X, y, model)
            T._assert_same(pipe, render(T._ctx(pipe, X, task)), X, case)
        except BaseException as exc:  # noqa: BLE001
            record(f"{case}/{task}", exc)
    for name, task in (("GradientBoostingClassifier", "classification"), ("HistGradientBoostingRegressor", "regression")):
        try:
            y = y_cls if task == "classification" else y_reg
            pipe = T._fit(T._USE_CASE_LIKE, X, y, T._make_model(name))
            T._assert_same(pipe, render(T._ctx(pipe, X, task)), X, name)
        except BaseException as exc:  # noqa: BLE001
            record(name, exc)
    for fn in (T.test_all_missing_row_and_missing_text_tokens, T.test_steps_and_models_that_cannot_convert_are_refused_with_a_code):
        try:
            fn()
        except BaseException as exc:  # noqa: BLE001
            record(fn.__name__[:30], exc)
    lines = [f"{k} <- {','.join(v)}" for k, v in groups.items()]
    assert not lines, "\n" + "\n".join(lines[:22])
