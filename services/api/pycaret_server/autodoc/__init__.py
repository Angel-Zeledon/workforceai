"""AutoDoc: technical documentation of one trained model, built from stored run data.

``template`` validates the per-workspace template (sections on/off and order,
title, header and footer text, logo), ``content`` turns the facts of a trial
(``model_report.facts``) and its blueprint into format-neutral sections,
``render`` writes them as HTML, PDF (the report's own ``pdfdoc`` writer) and
DOCX (a small WordprocessingML writer on the standard library). Every sentence
comes from a stored value with a fixed template; no LLM.
"""
