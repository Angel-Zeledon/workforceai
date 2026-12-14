"""Evidence packs: a signed ZIP that bundles what an auditor asks for about one model.

Light on purpose: importing this package imports nothing heavy (the verifier runs stand-alone).
Providers (what goes into the ZIP) register in :mod:`pycaret_server.evidence.providers`; the list
of provider modules is :data:`PROVIDER_MODULES`.
"""

from __future__ import annotations

import importlib

#: Modules that register evidence providers when imported. Wave-10 siblings add one line each.
PROVIDER_MODULES: tuple[str, ...] = (
    "pycaret_server.evidence.builtin",
    "pycaret_server.evidence.integrations",  # valreport, validator, fairness2, reasoncodes, backtest
)


def load_providers() -> None:
    """Import every provider module (idempotent)."""
    for name in PROVIDER_MODULES:
        importlib.import_module(name)
