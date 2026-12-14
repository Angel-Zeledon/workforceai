"""Agent core: versioned agent specs, a governed tool registry and a durable run loop.

The model proposes one JSON decision per step; deterministic code judges it (policy),
a human approves risky ones, and only our handlers execute. Not to be confused with
``pycaret_server.agents`` (compute agents that train models).
"""

from __future__ import annotations
