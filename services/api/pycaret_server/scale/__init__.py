"""Data at scale: partitioned Parquet datasets processed out of core.

Large tables are stored as Parquet parts in the object store
(:mod:`~pycaret_server.scale.store`) and read part by part, so statistics
(:mod:`~pycaret_server.scale.profile`), samples (:mod:`~pycaret_server.scale.sampling`),
data preparation (:mod:`~pycaret_server.scale.recipes`, DuckDB) and batch scoring
(:mod:`~pycaret_server.scale.batch`) never hold the whole table in memory.
Database sources are streamed into that layout by :mod:`~pycaret_server.scale.extract`.
"""

from __future__ import annotations
