"""Fleet operations for ML engineers (wave 2 ``ops-fleet``).

One place over what already exists: the serving gateway / runtimes (``serving_ops``), managed
compute (``compute``) and monitoring (``monitor2``). It adds

- the fleet table (every endpoint: state, SLO, error budget, drift, cost, owner),
- the platform autoscaler of pool-hosted runtimes (scale to zero, rps / latency targets),
- batch actions (rollback, scale, pause, resume) with a second-admin approval,
- pod logs of the workloads the platform started on a cluster,
- runbooks attached to alerts, and "on breach run workflow X" links to pipedag,
- the embedding / text drift view of one deployment.

Tables live in :mod:`pycaret_server.ops_fleet.models` (migration ``033c7586aaf7``).
"""
