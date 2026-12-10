-- Down of 1223: permanently closed branches become closed (restorable only if their period had not ended) again.
ALTER TABLE departments DROP COLUMN IF EXISTS purged_at;
