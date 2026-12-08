-- Down of 1011_trust_shadow.sql: the shadow-mode switches and the comparisons are lost (the evidence they gave to the
-- trust ladder disappears with them; autonomy levels stay as they are).
DROP TABLE IF EXISTS trust_shadow_cases;
DROP TABLE IF EXISTS trust_shadow_modes;
