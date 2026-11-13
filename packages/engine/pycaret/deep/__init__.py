"""Deep-learning estimators for the PyCaret engine (optional extras).

Nothing here is imported by ``import pycaret``. The estimator modules are only
touched when a container is constructed for a backend that is actually
installed, and the frameworks themselves are imported inside ``fit``.

Install with ``pip install pycaret[deep]`` (or ``[deep-torch]`` / ``[deep-keras]``).
Without an extra the containers deactivate themselves and the models are simply
absent from the catalogue. See :mod:`pycaret.deep.export` for the caveat on
exporting the bare network weights.
"""

from __future__ import annotations

from pycaret.deep._availability import keras_available, torch_available

__all__ = ["keras_available", "torch_available"]
