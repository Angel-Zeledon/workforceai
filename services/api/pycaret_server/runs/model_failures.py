"""Turn an algorithm's own exception into a coded reason with something to do about it.

One algorithm that cannot learn from this data must not read as a stack
message: its row of the leaderboard says, in the user's language, what was
wrong and what to change. The libraries only give English text, so the text is
matched here, once, and the result is a :class:`ModelFailure` the worker stores
like any other coded error (``errors.coded_params``). Anything unrecognised
becomes ``model_training_failed`` with the library's sentence cleaned of paths
and traces: never an uncoded exception.
"""

from __future__ import annotations

import re

from pycaret.api.param_checks import clean_reason
from pycaret.core.errors import PyCaretError

from pycaret_server.errors import coded_params


class ModelFailure(PyCaretError, RuntimeError):
    """A trial that failed for a reason the user can act on."""


_PARAM_RANGE = re.compile(
    r"The '(?P<param>\w+)' parameter of \w+ must be (?P<allowed>.+?)\. Got (?P<value>.+?) instead"
)
_XGB_RANGE = re.compile(
    r"value (?P<value>\S+) for Parameter (?P<param>\w+) should be (?P<allowed>.+)"
)
_LGBM_RANGE = re.compile(r"Check failed: \((?P<param>\w+)\) (?P<allowed>[<>=!]+ \(?[\d.]+\)?)")
_OD_RANGE = re.compile(r"(?P<param>\w+) (is set to|must be in) (?P<allowed>.+)")
_NEIGHBORS = re.compile(r"n_neighbors\s*[=<>]+.*?(?P<n>\d+).*?n_samples", re.S)
_CLUSTERS = re.compile(r"n_samples=(\d+) should be >= n_clusters=(\d+)|more clusters than samples")
_FEW_ROWS = re.compile(
    r"n_splits=|least populated class|test_size = |number of members in each class|"
    r"minimum of \d+ (is|are) required|"
    r"Found array with \d+ sample|should be >=? ?(the )?number of|must have at least|"
    r"n_samples|not enough (samples|data|observations)|less than k-?\d|"
    r"Singleton array|window_length|larger than (the )?(number|length)|"
    r"could not find a valid consensus set|valid cluster separation",
    re.I,
)
_SERIES_SHORT = re.compile(
    r"full seasonal cycles|complete cycles|sufficient observations|too few observations|"
    r"window.?length|not enough observations|sp.*larger than|larger than the (length|series)|"
    r"length of the (series|training)|initial values|periods must be larger",
    re.I,
)
_POSITIVE_SERIES = re.compile(
    r"strictly.?positive|multiplicative|must be (greater than|positive)|negative (values|or zero)",
    re.I,
)
_POSITIVE_TARGET = re.compile(
    r"label must be|target label is negative|negative values in (data|y)|y contains negative|"
    r"targets? (value )?must be|only non-negative",
    re.I,
)
_HUGE = re.compile(
    r"infinity|too large for dtype|overflow|non-finite|contains inf|array must not contain infs|"
    r"result too large",
    re.I,
)
_SINGULAR = re.compile(
    r"singular|not positive definite|did not converge|not full rank|collinear|ill-conditioned|"
    r"leading minor|SVD|covariance",
    re.I,
)
_ONE_CLASS = re.compile(
    r"only one class|at least 2 classes|number of classes has to be greater|"
    r"Target contains only one unique|least two classes",
    re.I,
)
_MEMORY = re.compile(r"unable to allocate|out of memory|bad allocation|cannot allocate", re.I)
_NAN = re.compile(r"contains NaN|cannot handle missing|Input contains NaN", re.I)
_NO_FEATURES = re.compile(
    r"at least one array or dtype is required|0 feature\(s\)|no features|"
    r"All features are either constant or ignored|Cannot set a DataFrame without columns",
    re.I,
)
_INCOMPATIBLE = re.compile(
    r"supports only|not supported|must be specified|only available if|can be used only|"
    r"can only work|early stopping|must be a square|combination|requires? ",
    re.I,
)


_NOTHING = re.compile(
    r"worse than random|can not be fit|index 0 is out of bounds|no valid split|all trials failed",
    re.I,
)


def coded_model_failure(
    exc: BaseException, *, model_id: str, rows: int | None = None, time_series: bool = False
) -> BaseException:
    """``exc`` itself when it carries a code, else the :class:`ModelFailure` it stands for."""
    if coded_params(exc)[0] is not None:
        return exc
    if isinstance(exc, (KeyboardInterrupt, SystemExit)):
        return exc
    reason = clean_reason(exc)
    failure = _classify(exc, reason, model_id, rows or 0, time_series)
    failure.__cause__ = exc
    return failure


def _classify(  # noqa: C901 - one ordered list of rules
    exc: BaseException, reason: str, model_id: str, rows: int, time_series: bool
) -> ModelFailure:
    name = type(exc).__name__
    if isinstance(exc, MemoryError) or _MEMORY.search(reason):
        return ModelFailure(
            f"{model_id} needs more memory than is available",
            code="model_out_of_memory",
            model_id=model_id,
        )
    if isinstance(exc, (ImportError, ModuleNotFoundError)):
        return ModelFailure(
            f"{model_id} is not installed on this server",
            code="model_not_installed",
            model_id=model_id,
            reason=reason,
        )
    if _NO_FEATURES.search(reason):
        return ModelFailure(
            "no usable feature column is left to learn from",
            code="data_no_usable_features",
        )
    if _NOTHING.search(reason):
        return ModelFailure(
            f"{model_id} found nothing to learn from these columns",
            code="model_nothing_to_learn",
            model_id=model_id,
        )
    m = _PARAM_RANGE.search(reason) or _XGB_RANGE.search(reason) or _LGBM_RANGE.search(reason)
    if m is None and ("must be in (" in reason or "Not in the range" in reason):
        m = _OD_RANGE.search(reason)
    if m:
        return ModelFailure(
            f"{model_id}: {m['param']} is outside what it accepts",
            code="model_param_out_of_range",
            model_id=model_id,
            param=m["param"],
            reason=reason,
        )
    if re.search(r"n_neighbors|neighbors", reason) and re.search(r"n_samples|samples", reason):
        return ModelFailure(
            f"{model_id} looks at more neighbours than there are rows to compare with",
            code="model_too_many_neighbors",
            model_id=model_id,
            rows=rows,
        )
    if _CLUSTERS.search(reason):
        return ModelFailure(
            f"{model_id} was asked for more clusters than there are rows",
            code="model_too_many_clusters",
            model_id=model_id,
            rows=rows,
        )
    if time_series:
        if _POSITIVE_SERIES.search(reason):
            return ModelFailure(
                f"{model_id} needs every value of the series to be above zero",
                code="model_needs_positive_series",
                model_id=model_id,
            )
        if _SERIES_SHORT.search(reason):
            return ModelFailure(
                f"{model_id} needs a longer series",
                code="model_series_too_short",
                model_id=model_id,
                reason=reason,
            )
    if _POSITIVE_TARGET.search(reason):
        return ModelFailure(
            f"{model_id}: these settings only accept positive target values",
            code="model_needs_positive_target",
            model_id=model_id,
        )
    if _ONE_CLASS.search(reason):
        return ModelFailure(
            f"{model_id} saw a single class in one of the training parts",
            code="model_single_class_in_fold",
            model_id=model_id,
        )
    if _NAN.search(reason):
        return ModelFailure(
            f"{model_id} cannot learn from missing values",
            code="model_missing_values",
            model_id=model_id,
        )
    if _HUGE.search(reason) or isinstance(exc, (OverflowError, FloatingPointError)):
        return ModelFailure(
            f"{model_id}: the numbers are too large for it to work with",
            code="model_values_too_large",
            model_id=model_id,
        )
    if name == "LinAlgError" or _SINGULAR.search(reason):
        return ModelFailure(
            f"{model_id} cannot separate columns that carry the same information",
            code="model_singular_data",
            model_id=model_id,
        )
    if _FEW_ROWS.search(reason):
        return ModelFailure(
            f"{model_id} needs more rows than this data has",
            code="model_needs_more_rows",
            model_id=model_id,
            rows=rows,
            reason=reason,
        )
    if _INCOMPATIBLE.search(reason):
        return ModelFailure(
            f"{model_id} cannot combine these settings: {reason}",
            code="model_params_incompatible",
            model_id=model_id,
            reason=reason,
        )
    return ModelFailure(
        f"{model_id} could not be trained: {reason}",
        code="model_training_failed",
        model_id=model_id,
        reason=f"{name}: {reason}" if name not in reason else reason,
    )
