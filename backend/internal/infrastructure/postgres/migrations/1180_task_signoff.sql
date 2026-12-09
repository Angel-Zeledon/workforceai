-- Sign-off steps of the department workflows (auditoría de negocio 2026-12-09): a step a person signs instead of an
-- agent doing it (the controller signs the close, a person approves the adjusting entries or a credit limit). The flag
-- comes only from a catalog template. Additive and idempotent: every existing task is an ordinary one.
ALTER TABLE tasks ADD COLUMN IF NOT EXISTS signoff boolean NOT NULL DEFAULT false;
