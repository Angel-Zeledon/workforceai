"""Statistics tools: classical tests, regression / GLM / mixed models, power, bootstrap and Bayesian estimates.

The heavy lifting lives in ``_stats_tests`` and ``_stats_models``; this module only lists the tools.
"""

from __future__ import annotations

from pycaret_server.science.catalog import Tool
from pycaret_server.science.tools import _stats_models, _stats_tests

TOOLS: list[Tool] = [*_stats_tests.TOOLS, *_stats_models.TOOLS]
