"""Additional trial export formats (PORPUSE.md §12 / sub-project E).

Six generators, one per format, each ``render(ExportContext) -> bytes | str``:

- ``python_script`` — standalone runnable inference script
- ``notebook``      — Jupyter ``.ipynb`` with narrated cells (raises
  ``ExportDependencyError`` without the ``notebook`` extra)
- ``joblib_export`` — canonical ``joblib.dump`` bytes
- ``onnx_export``   — best-effort ONNX conversion (raises
  ``OnnxNotSupportedError`` for known-incompatible model families)
- ``mlflow_export`` — hand-built MLflow model-directory zip (no ``mlflow``
  package import anywhere — see that module's docstring)
- ``bundle``        — the portable model bundle: a zip composed *from the
  generators above* plus pinned requirements, the input schema and a
  README. Composition, not a sixth implementation.

Wired up by ``pycaret_server.api.runs``'s
``GET /runs/{run_id}/trials/{trial_id}/export/{export_format}`` route.
"""

from __future__ import annotations

from pycaret_server.exports.common import (
    ExportContext,
    ExportDependencyError,
    build_export_context,
)
from pycaret_server.exports.onnx_export import OnnxNotSupportedError

__all__ = [
    "ExportContext",
    "ExportDependencyError",
    "OnnxNotSupportedError",
    "build_export_context",
]
