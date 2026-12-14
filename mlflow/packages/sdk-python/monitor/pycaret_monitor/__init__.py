"""pycaret-monitor: report predictions and ground truth to PyCaret Studio."""

from __future__ import annotations

from pycaret_monitor.monitor import Monitor, from_env

__all__ = ["Monitor", "from_env"]
