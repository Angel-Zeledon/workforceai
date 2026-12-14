"""Which automatic-feature-engineering candidate kinds an ONNX export can contain."""

from __future__ import annotations

#: Candidate kind -> step type it is built from (``None`` = depends on its settings).
_KIND_TO_STEP = {
    "date_parts": "date_features",
    "days_since": None,  # the days-since feature is fitted on the data: never exportable
    "group_stats": "group_statistics",
    "ratio": "numeric_combination",
    "difference": "numeric_combination",
    "product": "numeric_combination",
    "log_scale": "numeric_transform",
    "binning": "quantile_binning",
    "target_encoding": "target_encoding",
    "missing_flag": "missing_indicator",
    "frequency": "frequency_encoding",
    "text_length": "text_statistics",
}


def kind_supported(kind: str) -> bool:
    from pycaret.steps.autofe import onnx_blocker

    step = _KIND_TO_STEP.get(kind)
    if step is None:
        return False
    return onnx_blocker(step) is None
