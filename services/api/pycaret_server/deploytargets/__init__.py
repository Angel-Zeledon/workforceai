"""Deploy where the customer runs (WAVE14 ``deploytargets``).

A *deploy target* is a connection to a place that runs containers for the customer:
Kubernetes (plain Deployments or KServe), AWS SageMaker, Azure ML online endpoints, Google
Vertex AI endpoints or Google Cloud Run. The platform applies the deployment kit's container
to it, keeps the status in sync, moves traffic between two revisions (canary, blue/green) and
rolls back. Cloud SDKs are optional extras (``deploy-aws``, ``deploy-azure``, ``deploy-gcp``,
``deploy-k8s``) with permissive licenses and are only imported when a target of that kind is
used. Every promotion goes through the independent-validation gate
(:func:`pycaret_server.validation.require_validated`).
"""
