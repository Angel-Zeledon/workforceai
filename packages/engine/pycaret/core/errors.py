"""PyCaret 4.0 exception hierarchy.

Every error an engine operation raises should be (a subclass of) `PyCaretError`
so that a UI / agent caller can catch the engine's errors without also catching
unrelated upstream library errors.
"""

from __future__ import annotations


class PyCaretError(Exception):
    """Root of the PyCaret engine exception hierarchy."""


class ConfigurationError(PyCaretError, ValueError):
    """Raised when an experiment is configured with inconsistent parameters.

    Inherits from `ValueError` as well so existing sklearn-style try/except
    blocks continue to work.
    """


class NotFittedError(PyCaretError, RuntimeError):
    """Raised when an operation is invoked on an unfitted Experiment.

    Inherits from `RuntimeError` to match sklearn's `NotFittedError` behaviour
    (which is itself a `ValueError` — we stop short of that because it's
    semantically closer to a runtime-state mismatch).
    """


class UnknownModelError(PyCaretError, KeyError):
    """Raised when `create_model(id)` is called with an id not in the registry."""


class UnknownMetricError(PyCaretError, KeyError):
    """Raised when a metric name is referenced that isn't in the registry."""


class PredictSchemaError(PyCaretError, ValueError):
    """Raised when rows sent to a fitted pipeline do not match its training schema.

    ``code`` is a stable snake_case identifier (``predict_missing_columns``,
    ``predict_column_not_numeric``) and ``params`` the values the message
    names, so a server can turn it into a localized client error. A
    ``ValueError`` so callers that already catch sklearn's input errors keep
    working.
    """

    def __init__(self, code: str, message: str, **params: object) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.params = params
