"""Engine spec errors (``HpoSpecError``) as coded API errors.

Every code is a literal here so the error catalogue test can see it.
"""

from __future__ import annotations

from fastapi import status
from pycaret.core.hpo.space import HpoSpecError

from pycaret_server.errors import ApiError

_422 = status.HTTP_422_UNPROCESSABLE_CONTENT


def api_error(exc: HpoSpecError) -> ApiError:
    p = exc.params
    msg = str(exc)
    code = exc.code
    if code == "hpo_space_invalid":
        return ApiError(_422, "hpo_space_invalid", msg, reason=str(p.get("reason", msg))[:120])
    if code == "hpo_pruner_invalid":
        return ApiError(_422, "hpo_pruner_invalid", msg, reason=str(p.get("reason", msg))[:120])
    if code == "hpo_pruner_single_objective":
        return ApiError(_422, "hpo_pruner_single_objective", msg)
    if code == "hpo_sampler_invalid":
        return ApiError(_422, "hpo_sampler_invalid", msg, sampler=str(p.get("sampler", ""))[:30])
    if code == "hpo_sampler_unavailable":
        return ApiError(_422, "hpo_sampler_unavailable", msg, sampler=str(p.get("sampler", ""))[:30])
    if code == "hpo_sampler_not_applicable":
        return ApiError(_422, "hpo_sampler_not_applicable", msg, sampler=str(p.get("sampler", ""))[:30])
    if code == "hpo_grid_too_large":
        return ApiError(_422, "hpo_grid_too_large", msg, limit=int(p.get("limit", 0)))
    if code == "hpo_values_invalid":
        return ApiError(_422, "hpo_values_invalid", msg, count=int(p.get("count", 1)))
    if code == "hpo_params_invalid":
        return ApiError(_422, "hpo_params_invalid", msg, reason=str(p.get("reason", ""))[:80])
    if code == "hpo_trial_not_found":
        return ApiError(status.HTTP_404_NOT_FOUND, "hpo_trial_not_found", msg)
    return ApiError(_422, "hpo_spec_invalid", msg, reason=str(p.get("reason", msg))[:200])
