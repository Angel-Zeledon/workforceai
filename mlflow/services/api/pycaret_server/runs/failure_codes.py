"""Stable codes for why a run or trial failed.

``Run.error`` / ``Trial.error`` hold the raw ``"ValueError: ..."`` text from the
engine or the orchestrator. That text is English and technical, so responses
also carry ``error_code`` (+ ``error_params``): the web shows a localized
headline from ``runs:failure.<code>`` and keeps the raw text as "technical
details". The code is derived from the stored text when a row is serialised, so
no migration is needed and old rows are covered too.

These are not HTTP error codes (``errors:codes.*``); they describe a stored
training failure, and are all prefixed ``failure_``.
"""

from __future__ import annotations

import re
from typing import Any

_TRIALS_FAILED = re.compile(r"^(\d+) of (\d+) trials failed$")
# Written by ``billing.account_limits.TrainingTimeExceeded``.
_TIME_LIMITS = (
    (
        "failure_trial_time_limit",
        re.compile(r"stopped after (\d+) min, the time limit for one model"),
    ),
    (
        "failure_run_time_limit",
        re.compile(r"the run used its (\d+) min of training time on this plan"),
    ),
)

# (code, pattern) tried in order against the lower-cased text. Specific first.
_RULES: list[tuple[str, re.Pattern[str]]] = [
    ("failure_cancelled", re.compile(r"cancell?ed")),
    (
        "failure_out_of_memory",
        re.compile(r"memoryerror|unable to allocate|out of memory|cannot allocate memory|\boom\b"),
    ),
    ("failure_timeout", re.compile(r"timeouterror|timed out|time limit|deadline exceeded")),
    (
        "failure_missing_dependency",
        re.compile(r"modulenotfounderror|importerror|no module named|is not installed"),
    ),
    (
        "failure_bad_data",
        re.compile(
            r"input contains nan|contains nan|could not convert string to float|"
            r"keyerror|not in index|only one class|the least populated class|"
            r"found array with 0 sample|empty dataframe|no rows|cannot convert"
        ),
    ),
    (
        "failure_could_not_start",
        re.compile(
            r"could not start|could not enqueue|no worker|worker lost|worker (died|crashed)"
        ),
    ),
]


def classify_failure(error: str | None) -> tuple[str | None, dict[str, Any]]:
    """``(code, params)`` for a stored failure text; ``(None, {})`` when there is none.

    Anything not recognised is ``failure_unknown`` so the web can still show a
    localized headline instead of the raw exception.
    """
    if not error or not error.strip():
        return None, {}
    text = error.strip()
    m = _TRIALS_FAILED.match(text)
    if m:
        return "failure_trials_failed", {"failed": int(m.group(1)), "total": int(m.group(2))}
    for code, limit in _TIME_LIMITS:
        m = limit.search(text)
        if m:
            return code, {"minutes": int(m.group(1))}
    low = text.lower()
    for code, pattern in _RULES:
        if pattern.search(low):
            return code, {}
    return "failure_unknown", {}


def error_fields(error: str | None) -> dict[str, Any]:
    """``{"error_code": ..., "error_params": ...}`` to merge into a response."""
    code, params = classify_failure(error)
    return {"error_code": code, "error_params": params}
