-- Rollback of 1672_message_model.sql: which model gave each answer is LOST; the messages stay.
ALTER TABLE messages DROP COLUMN IF EXISTS model_provider;
ALTER TABLE messages DROP COLUMN IF EXISTS model_local;
