"""Managed elastic compute: Kubernetes executor, agent pools, project quotas.

* :mod:`.k8s` — a small Kubernetes REST client (in-cluster or kubeconfig credentials);
* :mod:`.models` — clusters, pools, pool nodes, project quotas;
* :mod:`.manifests` — pod specs for pool nodes, notebook servers and serving runtimes;
* :mod:`.scaler` — the tick that binds queued work to pool nodes, launches and stops them;
* :mod:`.quotas` / :mod:`.trial_limits` — per-project quotas and per-trial CPU / memory limits;
* :mod:`.checkpoints` — the checkpoint-resume store for preemptible training jobs;
* :mod:`.execution` — the ``ExecutionBackend`` the data-at-scale feature can target.
"""
