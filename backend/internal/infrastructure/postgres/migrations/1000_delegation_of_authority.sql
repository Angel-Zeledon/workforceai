-- Delegation of authority (docs/auditoria-negocio/aprobaciones-y-control.md, errors 1, 2, 3 and 7).
--
-- 1. An approval remembers who the rule that asked for it names (approver_kind / approver_ref: the direction, the budget
--    owner of the agent's department, its leader, the leader above, a person or a position), how long each level has
--    before the approval goes up (deadline_hours, business hours), how many levels it can go through (levels) and the
--    one it has reached (escalation_level). An approval nobody answers goes up level by level and only expires after the
--    last one.
-- 2. The rules that named "admin" or "owner" as approver now name "the direction": the behaviour is the same (the people
--    with that role decide), written as a business approver. Amounts without a currency stay in the organization's (USD
--    unless the rules say otherwise).
-- 3. "The one who asks does not approve" is ON for every organization: the rule is read as on unless the direction turned
--    it off (governance.allow_self_approval). The approvals still pending that a person asked for are closed to
--    their requester too.
-- Additive and idempotent. Down: backend/migrations/down/1000_delegation_of_authority_down.sql.

ALTER TABLE approvals ADD COLUMN IF NOT EXISTS approver_kind     TEXT    NOT NULL DEFAULT '';
ALTER TABLE approvals ADD COLUMN IF NOT EXISTS approver_ref      TEXT    NOT NULL DEFAULT '';
ALTER TABLE approvals ADD COLUMN IF NOT EXISTS deadline_hours    INTEGER NOT NULL DEFAULT 0 CHECK (deadline_hours >= 0);
ALTER TABLE approvals ADD COLUMN IF NOT EXISTS levels            INTEGER NOT NULL DEFAULT 0 CHECK (levels >= 0);
ALTER TABLE approvals ADD COLUMN IF NOT EXISTS escalation_level  INTEGER NOT NULL DEFAULT 0 CHECK (escalation_level >= 0);

-- Legacy tiers and action rules: "admin"/"owner" becomes "the direction".
UPDATE org_settings
   SET rules = jsonb_set(rules, '{governance,amount_tiers}',
       (SELECT COALESCE(jsonb_agg(CASE WHEN e ? 'approver' THEN e
                                       ELSE e || jsonb_build_object('approver', jsonb_build_object('kind', 'direction')) END ORDER BY ord), '[]'::jsonb)
          FROM jsonb_array_elements(rules #> '{governance,amount_tiers}') WITH ORDINALITY AS t(e, ord)))
 WHERE jsonb_typeof(rules #> '{governance,amount_tiers}') = 'array';

UPDATE org_settings
   SET rules = jsonb_set(rules, '{governance,action_roles}',
       (SELECT COALESCE(jsonb_agg(CASE WHEN e ? 'approver' THEN e
                                       ELSE e || jsonb_build_object('approver', jsonb_build_object('kind', 'direction')) END ORDER BY ord), '[]'::jsonb)
          FROM jsonb_array_elements(rules #> '{governance,action_roles}') WITH ORDINALITY AS t(e, ord)))
 WHERE jsonb_typeof(rules #> '{governance,action_roles}') = 'array';

-- "The one who asks does not approve", on for the approvals already waiting (the migration role bypasses RLS).
UPDATE approvals SET no_self_approval = true WHERE status = 'pending' AND requested_by <> '' AND NOT no_self_approval;
