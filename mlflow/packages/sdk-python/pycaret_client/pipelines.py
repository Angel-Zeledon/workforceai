"""Deprecated alias of :mod:`mlflow_es.pipelines` (``python -m pycaret_client.pipelines ...`` keeps working)."""

from __future__ import annotations

import sys

from mlflow_es.pipelines import (  # noqa: F401
    Pipeline,
    PipelineFactory,
    Step,
    main,
    param,
    pipeline,
    python_step,
    ref,
    to_yaml,
)

if __name__ == "__main__":
    sys.exit(main())
