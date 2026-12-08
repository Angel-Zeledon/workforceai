"""Data doctor: an automatic, deterministic check of a dataset before training.

Each finding has a severity (``blocker``, ``warning``, ``info``), a stable
``code`` the web translates, the affected columns, an English sentence plus a
"why it matters" sentence for API clients, and *fixes*: proposals that map to
settings the pipeline already has (leave a column out, add a step, balance the
classes). Nothing is applied here; the user applies a fix or dismisses it.

See :mod:`pycaret_server.data_doctor.checks` for the rules and
:func:`diagnose` for the caps (rows, columns, time).
"""

from pycaret_server.data_doctor.checks import (
    DOCTOR_VERSION,
    MAX_COLUMNS,
    MAX_ROWS,
    TIME_BUDGET_SECONDS,
    Finding,
    diagnose,
)

__all__ = [
    "DOCTOR_VERSION",
    "MAX_COLUMNS",
    "MAX_ROWS",
    "TIME_BUDGET_SECONDS",
    "Finding",
    "diagnose",
]
