"""Test the source tree of this package, not an older installed copy."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
# The SDK too: an older installed copy has no ``datasets.doctor``.
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "sdk-python"))
