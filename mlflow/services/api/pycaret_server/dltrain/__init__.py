"""Code-first training: environments, training jobs on compute agents, model packages.

Nothing in this package runs user code or opens a model file on the API server:
jobs run on the workspace's own compute agents, packages are kept under the agent
quarantine prefix, and the server only reads the JSON manifest it is sent.
"""
