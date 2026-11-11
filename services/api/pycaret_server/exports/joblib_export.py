"""Canonical ``joblib``-format export for a fitted trial pipeline.

Distinct from the pre-existing ``GET .../download`` endpoint: that route
streams the *cloudpickle* bytes ``RunOrchestrator`` already stored (a plain
pickle-protocol stream). This module re-serializes via ``joblib.dump``
itself, which wraps the same picklable object in joblib's own
numpy-array-aware container (with optional compression) — the format a
user who follows an "import joblib; joblib.load(...)" tutorial actually
expects when they ask for "Joblib" specifically, per PORPUSE.md listing it
as a bullet distinct from "Pickle".
"""

from __future__ import annotations

import io
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pycaret_server.exports.common import ExportContext


def render(ctx: ExportContext) -> bytes:
    """Return ``joblib.dump``-serialized bytes for the trial's pipeline."""
    import joblib

    buf = io.BytesIO()
    joblib.dump(ctx.pipeline, buf)
    return buf.getvalue()


def render_pickle(ctx: ExportContext) -> bytes:
    """Return plain ``pickle.dumps`` bytes (for ``pickle.load`` users)."""
    import pickle

    return pickle.dumps(ctx.pipeline, protocol=pickle.HIGHEST_PROTOCOL)
