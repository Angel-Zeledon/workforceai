"""Airflow provider for a PyCaret / mymlflow.com control plane (thin HTTP client)."""

from __future__ import annotations

__version__ = "0.1.0a0"


def get_provider_info() -> dict:
    return {
        "package-name": "airflow-provider-mymlflow",
        "name": "PyCaret control plane",
        "description": "Trigger and monitor DAG pipeline runs of a PyCaret control plane.",
        "connection-types": [
            {
                "connection-type": "pycaret",
                "hook-class-name": "airflow_provider_mymlflow.hooks.PyCaretHook",
            }
        ],
        "hook-class-names": ["airflow_provider_mymlflow.hooks.PyCaretHook"],
        "versions": [__version__],
    }
