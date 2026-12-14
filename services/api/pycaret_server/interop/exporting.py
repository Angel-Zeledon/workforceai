"""Render a registered model version in a portable format (for pushes to a bucket or the Hub)."""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from pycaret_server.interop.errors import InteropError

#: format -> (file name, media type)
FORMATS: dict[str, tuple[str, str]] = {
    "onnx": ("model.onnx", "application/octet-stream"),
    "joblib": ("model.joblib", "application/octet-stream"),
    "bundle": ("model-bundle.zip", "application/zip"),
}


def render_version(db: Session, version: Any, fmt: str) -> tuple[bytes, str, str]:
    """``(bytes, file name, media type)`` of ``version`` in ``fmt`` (``onnx``, ``joblib``, ``bundle``)."""
    from pycaret_server.db import Run, Trial
    from pycaret_server.exports import (
        ExportDependencyError,
        OnnxNotSupportedError,
        build_export_context,
    )

    if fmt not in FORMATS:
        raise InteropError(
            "export_format_unsupported",
            f"The format must be one of {', '.join(FORMATS)}.",
            formats=", ".join(FORMATS),
        )
    run = db.get(Run, version.run_id) if version.run_id else None
    trial = db.get(Trial, version.trial_id) if version.trial_id else None
    if run is None or trial is None or not trial.stored_path:
        raise InteropError(
            "model_version_not_exportable",
            "This model version has no trained pipeline to export (it was imported from outside).",
            status=409,
        )
    try:
        ctx = build_export_context(run, trial, db)
    except FileNotFoundError as exc:
        raise InteropError(
            "model_version_not_exportable", "The model file no longer exists.", status=410
        ) from exc
    try:
        if fmt == "onnx":
            from pycaret_server.exports import onnx_export

            data = onnx_export.render(ctx)
        elif fmt == "joblib":
            from pycaret_server.exports import joblib_export

            data = joblib_export.render(ctx)
        else:
            from pycaret_server.exports import bundle

            data = bundle.render(ctx)
    except (OnnxNotSupportedError, ExportDependencyError) as exc:
        raise InteropError("model_version_not_exportable", str(exc), status=422) from exc
    name, media = FORMATS[fmt]
    return (data.encode("utf-8") if isinstance(data, str) else data), name, media
