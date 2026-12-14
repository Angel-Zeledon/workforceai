"""Predictions and model health as data (``pred_sink``).

A deployment's batch, scheduled and sampled online predictions are kept in an append-only table that is
also a first-class data source (``predictions_<endpoint>``), next to a daily ``model_health_<endpoint>``
source, and can be written back to a customer database. Import the submodules you need; this file stays empty so
``db`` can import ``pred_sink.models`` without a cycle.
"""
