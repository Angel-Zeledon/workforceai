"""INT21b: the independent-validation gate on every promotion path.

Registration paths (promoted trials incl. hpo best-params fits, fine-tunes, training-job
packages, imported models) go through ``validation.may_become_current``; serving rollouts
and the pipedag ``deploy`` step call ``require_validated`` / park the model.
"""

from __future__ import annotations

import inspect
from types import SimpleNamespace

import pytest

from pycaret_server import validation
from pycaret_server.errors import ApiError


def _version():
    return SimpleNamespace(id="v1")


def test_new_version_becomes_current_when_validation_is_off(monkeypatch):
    seen = {}
    monkeypatch.setattr(validation, "require_validated", lambda db, **kw: seen.update(kw))
    assert validation.may_become_current(None, workspace_id="w", version=_version(), actor_id="u", action="register")
    assert seen["version_id"] == "v1" and seen["action"] == "register" and seen["actor_id"] == "u"


def test_new_version_is_parked_and_a_request_opened_while_validation_is_required(monkeypatch):
    def gate(db, **kw):
        raise ApiError(409, "validation_required", "needs validation")

    opened = []
    monkeypatch.setattr(validation, "require_validated", gate)
    monkeypatch.setattr(validation, "open_request", lambda db, ws, pid, vid, user, **kw: opened.append((ws, vid, kw["note"])))
    ok = validation.may_become_current(
        None, workspace_id="w", version=_version(), actor_id="u", action="finetune_register", open_request_note="ft"
    )
    assert ok is False and opened == [("w", "v1", "ft")]


def test_a_request_that_cannot_be_opened_does_not_fail_registration(monkeypatch):
    monkeypatch.setattr(validation, "require_validated", lambda db, **kw: (_ for _ in ()).throw(ApiError(409, "validation_required", "x")))

    def boom(*_a, **_k):
        raise ApiError(409, "validation_already_open", "open")

    monkeypatch.setattr(validation, "open_request", boom)
    assert validation.may_become_current(None, workspace_id="w", version=_version(), actor_id=None, action="x", open_request_note="n") is False


def test_other_gate_errors_propagate(monkeypatch):
    def gate(db, **kw):
        raise ApiError(403, "validator_cannot_promote", "no")

    monkeypatch.setattr(validation, "require_validated", gate)
    with pytest.raises(ApiError):
        validation.may_become_current(None, workspace_id="w", version=_version(), actor_id="u", action="register")


@pytest.mark.parametrize(
    ("module", "func", "needle"),
    [
        ("pycaret_server.api.runs", "promote_trial", "may_become_current"),
        ("pycaret_server.finetune.service", "_register_version", "may_become_current"),
        ("pycaret_server.dltrain.packages", "_registry_version", "may_become_current"),
        ("pycaret_server.api.serving", "start_rollout", "require_validated"),
        ("pycaret_server.api.serving", "rollout_action", "require_validated"),
        ("pycaret_server.pipedag.steps", "deploy", "is_active"),
    ],
)
def test_every_promotion_path_calls_the_gate(module, func, needle):
    import importlib

    fn = getattr(importlib.import_module(module), func)
    src = inspect.getsource(inspect.unwrap(fn))
    assert needle in src, f"{module}.{func} lost its validation gate"


def test_every_evaluation_cap_is_readable():
    """INT21b: the limits page/API shows every cap of PlanLimits (no silent gaps)."""
    from pycaret_server.api.billing import PlanLimitsRead
    from pycaret_server.config import PlanLimits

    missing = set(PlanLimits.model_fields) - set(PlanLimitsRead.model_fields)
    assert not missing, sorted(missing)
