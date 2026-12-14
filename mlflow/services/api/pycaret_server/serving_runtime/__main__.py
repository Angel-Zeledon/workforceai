"""``python -m pycaret_server.serving_runtime`` (same as ``pycaret-server serving-runtime``)."""

from __future__ import annotations

import sys

from pycaret_server.serving_runtime.runner import main

if __name__ == "__main__":
    sys.exit(main())
