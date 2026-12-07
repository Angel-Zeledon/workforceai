-- Down of 970_position_limits.sql: the capacity, the suggested specialty, the limits and the initial values of every
-- position are lost; positions and who holds them stay. Agents keep the level and the tone they have now.
ALTER TABLE office_positions DROP COLUMN IF EXISTS default_tone;
ALTER TABLE office_positions DROP COLUMN IF EXISTS default_level;
ALTER TABLE office_positions DROP COLUMN IF EXISTS spend_cap_usd;
ALTER TABLE office_positions DROP COLUMN IF EXISTS autonomy_ceiling;
ALTER TABLE office_positions DROP COLUMN IF EXISTS suggested_specialty;
ALTER TABLE office_positions DROP COLUMN IF EXISTS capacity;
