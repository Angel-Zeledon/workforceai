-- Back to the providers of 802. NOT VALID: rows of local servers already saved are kept, only new ones are refused.
ALTER TABLE org_llm_credentials DROP CONSTRAINT IF EXISTS org_llm_credentials_provider_check;
ALTER TABLE org_llm_credentials ADD CONSTRAINT org_llm_credentials_provider_check
    CHECK (provider IN ('deepseek', 'anthropic', 'openai', 'kimi', 'gemini', 'custom')) NOT VALID;
