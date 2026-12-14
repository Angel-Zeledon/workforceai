"""Stored run / trial failures carry a stable, localizable code."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from pycaret_server.runs.failure_codes import _RULES, classify_failure, error_fields

LOCALES = Path(__file__).resolve().parents[3] / "apps" / "web" / "src" / "i18n" / "locales"


@pytest.mark.parametrize(
    ("text", "code"),
    [
        ("MemoryError: Unable to allocate 3.2 GiB for an array", "failure_out_of_memory"),
        ("TimeoutError: trial timed out after 300s", "failure_timeout"),
        ("ModuleNotFoundError: No module named 'lightgbm'", "failure_missing_dependency"),
        ("ValueError: Input contains NaN", "failure_bad_data"),
        ("KeyError: 'target'", "failure_bad_data"),
        ("cancelled by user", "failure_cancelled"),
        ("Could not start the ensemble: RuntimeError: x", "failure_could_not_start"),
        ("ZeroDivisionError: division by zero", "failure_unknown"),
        ("a zoom call", "failure_unknown"),
    ],
)
def test_classify(text: str, code: str) -> None:
    assert classify_failure(text)[0] == code


def test_mixed_trial_counts_become_params() -> None:
    assert classify_failure("2 of 5 trials failed") == (
        "failure_trials_failed",
        {"failed": 2, "total": 5},
    )


def test_no_error_means_no_code() -> None:
    assert classify_failure(None) == (None, {})
    assert error_fields("  ") == {"error_code": None, "error_params": {}}


def test_every_code_has_a_headline_in_both_languages() -> None:
    codes = {c for c, _ in _RULES} | {"failure_trials_failed", "failure_unknown"}
    for lang in ("en", "es"):
        data = json.loads((LOCALES / lang / "runs.json").read_text(encoding="utf8"))
        have = set(data["failure"])
        assert codes <= have, (lang, sorted(codes - have))
        for code in codes:
            assert data["failure"][code]["title"].strip()
        assert not [k for k in have if not re.fullmatch(r"failure_[a-z_]+", k)]
