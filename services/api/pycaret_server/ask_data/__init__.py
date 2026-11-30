"""Ask your data: a strict query-plan DSL, an executor and the LLM glue.

The model only ever returns a *plan* (``dsl``); our own pandas code runs it
(``executor``). Nothing the model writes is evaluated.
"""
