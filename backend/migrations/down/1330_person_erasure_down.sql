-- Down of 1330_person_erasure.sql: the erasure ledger and the audit redaction ledger are lost, and the audit trail and
-- the versioned records go back to refusing every UPDATE (an entry already pseudonymized stays pseudonymized, but
-- audit.Verify would then report it as modified: take the ledger rows with you before running this).
DROP TABLE IF EXISTS audit_redactions;
DROP TABLE IF EXISTS person_erasures;
DROP FUNCTION IF EXISTS audit_redactions_append_only();

CREATE OR REPLACE FUNCTION audit_logs_append_only() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'DELETE' AND app_purging_org(OLD.org_id) THEN
        RETURN OLD;
    END IF;
    RAISE EXCEPTION 'audit_logs is append-only' USING ERRCODE = 'insufficient_privilege';
END
$$;

CREATE OR REPLACE FUNCTION artifact_versions_append_only() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'DELETE' AND (pg_trigger_depth() > 1 OR app_purging_org(OLD.org_id)) THEN
        RETURN OLD;
    END IF;
    RAISE EXCEPTION 'artifact_versions is append-only' USING ERRCODE = 'insufficient_privilege';
END
$$;

CREATE OR REPLACE FUNCTION drive_versions_append_only() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'DELETE' AND (pg_trigger_depth() > 1 OR app_purging_org(OLD.org_id)) THEN
        RETURN OLD;
    END IF;
    RAISE EXCEPTION 'drive_versions is append-only' USING ERRCODE = 'insufficient_privilege';
END
$$;

CREATE OR REPLACE FUNCTION skill_versions_append_only() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'DELETE' AND (pg_trigger_depth() > 1 OR app_purging_org(OLD.org_id)) THEN
        RETURN OLD;
    END IF;
    RAISE EXCEPTION 'skill_versions is append-only' USING ERRCODE = 'insufficient_privilege';
END
$$;

CREATE OR REPLACE FUNCTION agent_config_versions_immutable() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'agent_config_versions is append-only';
END
$$;

DROP FUNCTION IF EXISTS immutable_change_allowed(TEXT, TEXT, JSONB, JSONB, TEXT[]);
DROP FUNCTION IF EXISTS app_erasing_person(TEXT);
