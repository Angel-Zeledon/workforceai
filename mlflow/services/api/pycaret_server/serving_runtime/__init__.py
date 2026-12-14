"""Standalone model-serving runtime (one process per runtime, many models each).

Opt-in per deployment; in-process serving (``pycaret_server.serving``) stays the default.
See ``app.py`` for the HTTP contract and ``models.py`` for the model interface.
"""
