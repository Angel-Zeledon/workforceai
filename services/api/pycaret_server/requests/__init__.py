"""Data-science requests and materialised datasets (package ``requests-materialize``).

Two pieces that close the analyst -> data scientist hand-off:

* :mod:`~pycaret_server.requests.service` - a *request* ("ask data science"): a question from an
  analyst with its context (a saved query, a pivot, a dashboard, a dataset), a status flow
  ``open -> accepted -> in_progress -> delivered``, comments, the deliverables that answer it
  (a run, a model, a deployment, a dashboard) and notifications.
* :mod:`~pycaret_server.requests.materialize` - a saved query or pivot kept as an immutable,
  versioned dataset, once or on a schedule, with lineage and row security carried over.

This is ``pycaret_server.requests``, not the HTTP library: every module here uses absolute
imports, so ``import requests`` elsewhere still means the third-party package.
"""
