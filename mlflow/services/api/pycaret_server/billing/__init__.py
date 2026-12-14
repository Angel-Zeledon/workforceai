"""Workspace plans, quotas and (optional) Stripe billing — Studio v2, Task 28.

``plans`` resolves a workspace's effective plan and enforces its limits;
``stripe_gateway`` is the only module that imports the optional ``stripe``
SDK; ``webhook`` turns verified Stripe events into plan changes.
"""
