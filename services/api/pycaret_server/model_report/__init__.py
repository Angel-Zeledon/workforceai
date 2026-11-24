"""One-click plain-language PDF report of a trained model ("explain it to my boss").

``facts`` reads the stored data of a trial, ``text`` turns the facts into
localised sentences with fixed templates (no LLM; every sentence comes from a
stored value) and ``pdfdoc`` lays them out as a short A4 document.
"""
