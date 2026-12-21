-- The model that gave each answer of the chat: its provider and whether it runs inside the company's network (NULL = not known:
-- a person, the system, a canned line, and everything written before this migration). Idempotent.
ALTER TABLE messages ADD COLUMN IF NOT EXISTS model_provider TEXT NOT NULL DEFAULT '';
ALTER TABLE messages ADD COLUMN IF NOT EXISTS model_local BOOLEAN;
