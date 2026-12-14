"""Connectors: every source a data engineer, data scientist or analyst can connect to.

This package extends the one driver registry (``datasources.factory``); it is not a second
system. Three things live here:

* ``spec`` + ``catalog_*``: plain-data descriptions of each kind (gallery group, form fields,
  optional package and licence, capabilities). Listing them imports no client library.
* ``drivers_*``: the drivers of the kinds added by this package. Client libraries are optional
  extras and are imported inside the method that needs them.
* shared parts: ``document`` (NoSQL base), ``dbapi`` (guarded SQL over a DBAPI connection),
  ``incremental`` (sync only new rows), ``browse`` (schema browser), ``limits`` (plan caps),
  ``errors`` (coded failures).

:func:`register_all` is called by ``datasources.factory`` when the registry is built.
"""

from __future__ import annotations

import importlib
import logging
from typing import Any

_log = logging.getLogger(__name__)

#: Driver modules; each exposes ``build() -> dict[kind, driver instance]``.
_DRIVER_MODULES: tuple[str, ...] = (
    "drivers_files",
    "drivers_sql",
    "drivers_cloud",
    "drivers_nosql",
)


def register_all() -> list[str]:
    """Register the drivers of every connector module; returns the kinds added."""
    from pycaret_server.connectors import errors  # noqa: F401 - merges the new error codes
    from pycaret_server.datasources.factory import register

    added: list[str] = []
    for name in _DRIVER_MODULES:
        try:
            mod = importlib.import_module(f"pycaret_server.connectors.{name}")
        except ModuleNotFoundError as exc:
            if exc.name == f"pycaret_server.connectors.{name}":
                continue
            raise
        drivers: dict[str, Any] = mod.build()
        for kind, driver in drivers.items():
            register(kind, driver)
            added.append(kind)
    return added


# Import order: ``datasources`` builds the driver registry and calls ``register_all`` (above) when
# it loads. Importing it last here, whichever connectors module a caller touches first, makes the
# registry (and so every driver module) load in the same order every time, never while one of
# this package's modules is half-initialised.
import pycaret_server.datasources  # noqa: E402, F401
