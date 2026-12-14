"""Semantic models: entities over data sources, relationships, measures, hierarchies.

A model is a declarative JSON spec (``spec.py``) compiled into pandas operations
(``query.py``) through the same row caps and filter grammar Ask your data uses. There
is no general filter-context language: a measure is an aggregate, a governed metric or
a formula over other measures with a small fixed set of time helpers.
"""
