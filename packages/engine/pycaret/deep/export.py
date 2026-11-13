"""Native-format export for fitted deep-learning estimators (`.keras` / `.pth`).

Standalone by design: this module is called *by* the export/bundle layer, it
does not call it. The whole interface is
:func:`find_native_export` (ask "does this pipeline contain a network?") and
:func:`export_native_weights` (write it).

.. warning::

   **A `.keras` or `.pth` file alone cannot make a correct prediction.**

   Every PyCaret run fits a preprocessing pipeline — imputation, encoding,
   scaling, feature selection — and the network is trained on that pipeline's
   *output*, not on the user's raw columns. Feeding raw data to the exported
   weights produces numbers that look plausible and are wrong, with no error
   raised. The native file is for inspection, transfer learning, and loading
   into a serving stack that already has the pipeline; the joblib artifact
   (preprocessing **plus** model) remains the thing you predict with.

   :data:`NATIVE_EXPORT_WARNING` is this paragraph in one string, so any caller
   can surface it in a UI or drop it into a bundle README.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

__all__ = [
    "NATIVE_EXPORT_WARNING",
    "NativeExport",
    "export_native_weights",
    "find_native_export",
]

NATIVE_EXPORT_WARNING = (
    "This file contains ONLY the trained network. It is not sufficient to make a "
    "prediction. The model was trained on the output of this run's fitted "
    "preprocessing pipeline (imputation, encoding, scaling, feature selection); "
    "feeding it raw input columns yields silently incorrect results — no error is "
    "raised. Use the joblib pipeline artifact for inference, and treat this file as "
    "a weights export for inspection, transfer learning, or a serving stack that "
    "already holds the same fitted pipeline."
)

# Bumped if the `.pth` payload layout changes, so a future loader can branch.
_TORCH_PAYLOAD_VERSION = 1


@dataclass(frozen=True)
class NativeExport:
    """What a fitted estimator can be exported as, before anything is written.

    Attributes
    ----------
    framework : {'keras', 'torch'}
        Which backend fitted the estimator.
    suffix : {'.keras', '.pth'}
        The natural on-disk extension for that framework.
    estimator : Any
        The PyCaret wrapper (``KerasMLPClassifier`` / ``TorchMLPRegressor`` / …)
        located inside the pipeline.
    step_name : str or None
        The pipeline step it was found under, or ``None`` when a bare estimator
        was passed.
    warning : str
        :data:`NATIVE_EXPORT_WARNING`. Carried on the result so a caller that
        never reads this module's docstring still cannot ship the file without
        the caveat in hand.
    """

    framework: str
    suffix: str
    estimator: Any
    step_name: str | None
    warning: str = NATIVE_EXPORT_WARNING


def _classify(estimator: Any) -> tuple[str, str] | None:
    """Return ``(framework, suffix)`` for a fitted deep estimator, else ``None``.

    Detection is by module path rather than ``isinstance`` so that neither
    framework has to be importable to answer "no".
    """
    module = type(estimator).__module__
    if not module.startswith("pycaret.deep."):
        return None
    if not hasattr(estimator, "net_"):
        # Unfitted: there are no weights to export yet.
        return None
    if module.endswith("keras_estimators"):
        return ("keras", ".keras")
    if module.endswith("torch_estimators"):
        return ("torch", ".pth")
    return None


def find_native_export(obj: Any) -> NativeExport | None:
    """Locate an exportable network inside a pipeline, or return ``None``.

    Parameters
    ----------
    obj : sklearn Pipeline or estimator
        Typically the ``CreateResult.pipeline`` a run persisted.

    Returns
    -------
    NativeExport or None
        ``None`` for every classical model, which is the common case — callers
        should treat it as "this trial has no native artifact", not as an error.
    """
    steps = getattr(obj, "steps", None)
    if steps is not None:
        # Walk backwards: the estimator is the last step of a PyCaret pipeline.
        for name, step in reversed(list(steps)):
            found = _classify(step)
            if found is not None:
                return NativeExport(
                    framework=found[0], suffix=found[1], estimator=step, step_name=name
                )
        return None
    found = _classify(obj)
    if found is None:
        return None
    return NativeExport(framework=found[0], suffix=found[1], estimator=obj, step_name=None)


def _export_keras(estimator: Any, path: Path) -> None:
    """Write a Keras 3 ``.keras`` archive (architecture + weights + compile state)."""
    estimator.net_.model_.save(str(path))


def _export_torch(estimator: Any, path: Path) -> None:
    """Write a ``.pth`` payload: state dict plus enough metadata to rebuild the net.

    A bare ``state_dict`` is the convention, but on its own it does not say how
    many inputs the first layer takes or what the class order was — so reloading
    it requires guessing the architecture. The extra keys are all plain Python
    scalars/containers, which keeps the file loadable under torch's
    ``weights_only=True`` default.
    """
    import torch

    module = estimator.net_.module_
    classes = getattr(estimator, "classes_", None)
    payload: dict[str, Any] = {
        "format_version": _TORCH_PAYLOAD_VERSION,
        "state_dict": module.state_dict(),
        "estimator_class": type(estimator).__name__,
        "hyperparameters": {k: _plain(v) for k, v in estimator.get_params(deep=False).items()},
        "n_features_in": int(getattr(estimator, "n_features_in_", 0)),
        "classes": [_plain(c) for c in classes] if classes is not None else None,
        "warning": NATIVE_EXPORT_WARNING,
    }
    torch.save(payload, str(path))


def _plain(value: Any) -> Any:
    """Coerce numpy scalars to Python builtins so the payload stays weights-only safe."""
    item = getattr(value, "item", None)
    if callable(item) and getattr(value, "shape", None) == ():
        return item()
    if isinstance(value, (list, tuple)):
        return type(value)(_plain(v) for v in value)
    return value


def export_native_weights(
    obj: Any,
    destination: str | Path,
    *,
    basename: str = "model",
) -> Path | None:
    """Write the fitted network in its framework's native format.

    Parameters
    ----------
    obj : sklearn Pipeline or estimator
        The fitted pipeline (or bare estimator) to export from.
    destination : str or Path
        A directory (the filename becomes ``<basename><suffix>``) or an explicit
        file path whose suffix already matches the framework.
    basename : str, default='model'
        Filename stem used when ``destination`` is a directory.

    Returns
    -------
    Path or None
        Path to the written file, or ``None`` when ``obj`` holds no fitted deep
        estimator. Returning ``None`` rather than raising is deliberate: the
        export layer runs this against every trial, and "classical model, no
        native artifact" is the normal answer.

    Warnings
    --------
    The written file is **not** sufficient for inference on its own — see
    :data:`NATIVE_EXPORT_WARNING` and this module's docstring.
    """
    info = find_native_export(obj)
    if info is None:
        return None

    dest = Path(destination)
    if dest.suffix == info.suffix:
        path = dest
        path.parent.mkdir(parents=True, exist_ok=True)
    else:
        dest.mkdir(parents=True, exist_ok=True)
        path = dest / f"{basename}{info.suffix}"

    if info.framework == "keras":
        _export_keras(info.estimator, path)
    else:
        _export_torch(info.estimator, path)
    return path
