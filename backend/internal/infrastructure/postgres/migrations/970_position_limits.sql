-- A position with capacity, a suggested specialty and its own limits (docs/superpowers/specs/2026-12-07-puesto-agente-
-- configuracion-design.md, P4). Per position:
--   capacity            how many agents may hold it (0 = unlimited); the server refuses a hire or an assignment into a full one
--   suggested_specialty the role template (specialty) a hire into the position starts from ('' = none)
--   autonomy_ceiling    highest autonomy of its occupants ('' = none of its own): the strictest of it, the specialty's and the
--                       ceilings of the positions above applies
--   spend_cap_usd       monthly spend cap of each occupant (0 = none of its own): the strictest of it, the agent's own cap and
--                       the caps of the positions above applies
--   default_level       level a newly hired occupant starts with ('' = what its specialty gives), never above the ceiling
--   default_tone        tone a newly hired occupant starts with ('' = the organization's)
-- Additive and idempotent: every existing position stays as it was (unlimited, no ceiling, no cap). Down:
-- backend/migrations/down/970_position_limits_down.sql.

ALTER TABLE office_positions ADD COLUMN IF NOT EXISTS capacity            INTEGER NOT NULL DEFAULT 0 CHECK (capacity >= 0);
ALTER TABLE office_positions ADD COLUMN IF NOT EXISTS suggested_specialty TEXT NOT NULL DEFAULT '';
ALTER TABLE office_positions ADD COLUMN IF NOT EXISTS autonomy_ceiling    TEXT NOT NULL DEFAULT '' CHECK (autonomy_ceiling IN ('', 'suggest', 'approve_each', 'rules', 'autonomous'));
ALTER TABLE office_positions ADD COLUMN IF NOT EXISTS spend_cap_usd       DOUBLE PRECISION NOT NULL DEFAULT 0 CHECK (spend_cap_usd >= 0);
ALTER TABLE office_positions ADD COLUMN IF NOT EXISTS default_level       TEXT NOT NULL DEFAULT '' CHECK (default_level IN ('', 'suggest', 'approve_each', 'rules', 'autonomous'));
ALTER TABLE office_positions ADD COLUMN IF NOT EXISTS default_tone        TEXT NOT NULL DEFAULT '';
