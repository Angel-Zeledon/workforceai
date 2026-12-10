"""Turn a notebook into a pipeline step description (interface for the DAG pipelines, wave12 PIPEDAG).

The step is declarative: ``runner`` names the service call that executes it
(``pycaret_server.notebooks.jobs.submit_run``), ``parameters`` come from the notebook's ``parameters``
cell, and ``outputs`` says what a finished run leaves behind. No code of the notebook is interpreted here.
"""

from __future__ import annotations

from typing import Any

from pycaret_server.notebooks import content as nbc

STEP_KIND = "notebook"
RUNNER = "pycaret_server.notebooks.jobs.submit_run"


def build_step(
    *, notebook_id: str, name: str, version: int, content: dict[str, Any], kernel: str = "python3"
) -> dict[str, Any]:
    schema = nbc.parameter_schema(content)
    return {
        "kind": STEP_KIND,
        "name": name,
        "runner": RUNNER,
        "notebook_id": notebook_id,
        "version": version,
        "kernel": kernel,
        "parameters": schema,
        "inputs": {"parameters": {k: v["default"] for k, v in schema.items()}},
        "outputs": {"executed_notebook": "NotebookRun.output_uri", "status": "NotebookRun.status"},
        "resources": {"runs_on": "compute_agent"},
        "code_cells": sum(1 for c in content.get("cells", []) if c.get("cell_type") == "code"),
    }
