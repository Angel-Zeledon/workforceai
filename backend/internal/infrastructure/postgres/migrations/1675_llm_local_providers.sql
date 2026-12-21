-- The company's own model servers (vLLM, Ollama, LM Studio, TGI) and Azure OpenAI: the settings page offers them
-- (application.LLMCatalog) but the CHECK of 802 refused to store them.
-- Idempotent.

ALTER TABLE org_llm_credentials DROP CONSTRAINT IF EXISTS org_llm_credentials_provider_check;
ALTER TABLE org_llm_credentials ADD CONSTRAINT org_llm_credentials_provider_check
    CHECK (provider IN ('deepseek', 'anthropic', 'openai', 'kimi', 'gemini', 'custom', 'vllm', 'ollama', 'lmstudio', 'tgi', 'azure_openai'));
