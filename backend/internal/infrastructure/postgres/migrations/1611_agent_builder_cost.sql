ALTER TABLE agent_builder_drafts ADD COLUMN IF NOT EXISTS preview_cost_micro BIGINT NOT NULL DEFAULT 0;
