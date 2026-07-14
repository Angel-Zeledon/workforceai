from __future__ import annotations

import pytest


def test_step_card_to_dict_round_trips_json():
    from pycaret.api.cards import ParameterCard, ParameterKind, StepCard

    card = StepCard(
        id="standard_scaler",
        name="Standard Scaler",
        category="scaling",
        description="Zero mean, unit variance.",
        applicable_dtypes=["numeric"],
        param_schema=[
            ParameterCard(name="with_mean", kind=ParameterKind.BOOL, default=True),
        ],
    )
    d = card.to_dict()
    assert d["id"] == "standard_scaler"
    assert d["param_schema"][0]["kind"] == "bool"
    import json

    json.dumps(d)  # must not raise


def test_register_step_and_get_step():
    from pycaret.steps.base import STEP_REGISTRY, TransformStep, get_step, register_step

    @register_step
    class _DummyStep(TransformStep):
        id = "dummy_step_for_test"
        name = "Dummy"
        category = "structural"
        applicable_dtypes = ["any"]

        @classmethod
        def param_schema(cls):
            return []

        @classmethod
        def build(cls, params):
            return "passthrough"

    assert "dummy_step_for_test" in STEP_REGISTRY
    assert get_step("dummy_step_for_test") is _DummyStep

    with pytest.raises(KeyError):
        get_step("does_not_exist")
