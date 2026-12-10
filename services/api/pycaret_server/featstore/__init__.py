"""Feature store: reusable feature definitions over data sources.

- :mod:`.definition` validates a feature view against its source columns;
- :mod:`.offline` builds point-in-time correct training tables (no leakage);
- :mod:`.online` publishes the newest values per entity (materialization)
  and reads them back at prediction time;
- :mod:`.stats` computes per-feature statistics and drift (the drift math
  is the deployment monitor's, ``drift_monitor._score_features``);
- :mod:`.lineage` lists what was trained on or reads each view;
- :mod:`.service` holds access rules, versioning, scheduling and serialisers.

The online store is a table of the application database
(``feature_online_rows``), indexed by view and entity key.
"""

from __future__ import annotations
