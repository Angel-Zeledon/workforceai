"""LLM endpoints: workspace-level aliases in front of OpenAI-compatible and Anthropic servers.

``/llm/v1`` is the OpenAI-format gateway (chat completions, embeddings,
models); ``/api/v1/.../llm-providers|llm-endpoints|llm-prices|llm-usage`` is
the management API. Off unless ``PYCARET_LLM_ENDPOINTS_ENABLED=true``.
"""
