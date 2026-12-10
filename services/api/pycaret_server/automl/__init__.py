"""AutoML depth modes, search log, leaderboard insights, blueprints and exports.

Layered on the existing compare-run machinery (``runs/dispatch.py`` decomposes
a run into one trial per algorithm; ``runs/orchestrator.py`` trains them):
nothing here trains a model on its own.
"""
