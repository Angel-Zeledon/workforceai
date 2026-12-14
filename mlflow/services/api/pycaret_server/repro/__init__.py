"""Reproducibility: record what a run was trained on, with and where; run it again and compare.

``fingerprint`` captures facts (data hash, environment, git, hardware, seeds), ``determinism``
warns about what will not repeat exactly, ``compare`` judges two sets of metrics, ``lock``
renders an environment as requirements.txt / conda, ``service`` writes the immutable rows.
"""
