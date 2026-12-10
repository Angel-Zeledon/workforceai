"""RAG pipeline builder, gateway guardrails, session / tool-call evaluation and the playground.

Everything here sits on existing seams: documents are parsed by :mod:`pycaret_server.rag`,
every model call goes through the gateway path (:mod:`pycaret_server.llm_endpoints.internal`),
so budgets, caps, the egress guard and usage rows apply, and traces use :mod:`pycaret_server.genai`.
LLM output is advisory: a judge score or a guardrail verdict never changes data by itself.
"""
