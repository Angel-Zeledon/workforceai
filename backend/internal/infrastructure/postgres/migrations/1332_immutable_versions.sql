-- Immutable records of change: the version history of an agent's profile, the house rules and the project templates,
-- the promotions between environments and the chargeback log can be appended to and read, never rewritten or erased
-- by the application. Two layers, like audit_logs: the application role loses UPDATE and DELETE, and a trigger refuses
-- the change for everybody else too (the owner included). Only two doors stay open, both on the owner connection and
-- both narrow: the purge of a whole organization (app.purge_org) and a person's erasure (app.erase_org), which may
-- rewrite the attribution columns of a record (who wrote it) and nothing else (immutable_change_allowed, 1330).
--
-- agent_promotions is a decision record: a request is inserted pending and decided ONCE. The application keeps UPDATE
-- on the decision columns only (column privilege) and the trigger lets a row change only while it is still pending;
-- a decided promotion (applied, rejected, cancelled, superseded) is frozen, and its request columns never change.
-- Idempotent. Down: backend/migrations/down/1332_immutable_versions_down.sql.

CREATE OR REPLACE FUNCTION immutable_versions_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    -- TG_ARGV: the attribution columns an erasure of a person may rewrite.
    IF immutable_change_allowed(TG_OP, OLD.org_id, to_jsonb(OLD), to_jsonb(NEW), TG_ARGV) THEN
        RETURN CASE WHEN TG_OP = 'DELETE' THEN OLD ELSE NEW END;
    END IF;
    RAISE EXCEPTION '% is append-only', TG_TABLE_NAME USING ERRCODE = 'insufficient_privilege';
END
$$;

DROP TRIGGER IF EXISTS agent_profile_versions_append_only ON agent_profile_versions;
CREATE TRIGGER agent_profile_versions_append_only BEFORE UPDATE OR DELETE ON agent_profile_versions
    FOR EACH ROW EXECUTE FUNCTION immutable_versions_guard('author');

DROP TRIGGER IF EXISTS house_rules_versions_append_only ON house_rules_versions;
CREATE TRIGGER house_rules_versions_append_only BEFORE UPDATE OR DELETE ON house_rules_versions
    FOR EACH ROW EXECUTE FUNCTION immutable_versions_guard('author_id', 'author_name');

DROP TRIGGER IF EXISTS project_template_versions_append_only ON project_template_versions;
CREATE TRIGGER project_template_versions_append_only BEFORE UPDATE OR DELETE ON project_template_versions
    FOR EACH ROW EXECUTE FUNCTION immutable_versions_guard('saved_by');

DROP TRIGGER IF EXISTS chargeback_log_append_only ON chargeback_log;
CREATE TRIGGER chargeback_log_append_only BEFORE UPDATE OR DELETE ON chargeback_log
    FOR EACH ROW EXECUTE FUNCTION immutable_versions_guard('actor');

-- agent_promotions: frozen once decided.
CREATE OR REPLACE FUNCTION agent_promotions_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    request_cols TEXT[] := ARRAY['status', 'applied_version', 'applied_hash', 'partial', 'decided_by', 'decided_at',
                                 'decision_note', 'override', 'override_reason', 'sole', 'gate', 'bindings'];
BEGIN
    IF TG_OP = 'UPDATE' AND OLD.status = 'pending' AND (to_jsonb(NEW) - request_cols) = (to_jsonb(OLD) - request_cols) THEN
        RETURN NEW; -- the one decision of a request: nothing of the request itself changes
    END IF;
    IF immutable_change_allowed(TG_OP, OLD.org_id, to_jsonb(OLD), to_jsonb(NEW), ARRAY['author', 'requested_by', 'decided_by']) THEN
        RETURN CASE WHEN TG_OP = 'DELETE' THEN OLD ELSE NEW END;
    END IF;
    RAISE EXCEPTION 'agent_promotions is append-only once decided' USING ERRCODE = 'insufficient_privilege';
END
$$;
DROP TRIGGER IF EXISTS agent_promotions_append_only ON agent_promotions;
CREATE TRIGGER agent_promotions_append_only BEFORE UPDATE OR DELETE ON agent_promotions
    FOR EACH ROW EXECUTE FUNCTION agent_promotions_guard();

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_user') THEN
        REVOKE UPDATE, DELETE ON agent_profile_versions, house_rules_versions, project_template_versions, chargeback_log FROM app_user;
        REVOKE UPDATE, DELETE ON agent_promotions FROM app_user;
        GRANT UPDATE (status, applied_version, applied_hash, partial, decided_by, decided_at, decision_note, override,
                      override_reason, sole, gate, bindings) ON agent_promotions TO app_user;
    END IF;
END
$$;
