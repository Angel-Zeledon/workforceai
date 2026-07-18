"""Additional trial export formats (PORPUSE.md §12 / sub-project E).

Five generators, one per format, each ``render(ExportContext) -> bytes | str``:

- ``python_script`` — standalone runnable inference script
- ``notebook``      — Jupyter ``.ipynb`` with narrated cells
- ``joblib_export`` — canonical ``joblib.dump`` bytes
- ``onnx_export``   — best-effort ONNX conversion (raises
  ``OnnxNotSupportedError`` for known-incompatible model families)
- ``mlflow_export`` — hand-built MLflow model-directory zip (no ``mlflow``
  package import anywhere — see that module's docstring)

Wired up by ``pycaret_server.api.runs``'s
``GET /runs/{run_id}/trials/{trial_id}/export/{export_format}`` route.
"""

from __future__ import annotations

from pycaret_server.exports.common import ExportContext, build_export_context
from pycaret_server.exports.onnx_export import OnnxNotSupportedError

__all__ = [
    "ExportContext",
    "OnnxNotSupportedError",
    "build_export_context",
]
