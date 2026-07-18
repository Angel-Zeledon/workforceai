from __future__ import annotations

import pytest


def test_list_steps_includes_every_registered_type():
    from pycaret.api.describe import list_steps
    from pycaret.steps.base import STEP_REGISTRY

    cards = list_steps()
    assert {c.id for c in cards} == set(STEP_REGISTRY)
    assert len(cards) >= 24  # the full v1 catalog


def test_describe_step_returns_matching_card():
    from pycaret.api.describe import describe_step

    card = describe_step("standard_scaler")
    assert card.id == "standard_scaler"
    assert card.category == "scaling"


def test_describe_step_unknown_id_raises_key_error():
    from pycaret.api.describe import describe_step

    with pytest.raises(KeyError):
        describe_step("not_a_real_step")


def test_every_step_card_is_json_safe():
    import json

    from pycaret.api.describe import list_steps

    for card in list_steps():
        json.dumps(card.to_dict())
