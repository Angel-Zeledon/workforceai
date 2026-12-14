-- Right of access and erasure for ONE person (GDPR art. 15 and 17): internal/tenantdata/person*.go.
--
-- person_erasures    one row per erasure: the pseudonym that replaced the person, who asked, what was done (counts only,
--                    never a name) and the mapping key. The pseudonym is HMAC-SHA256(erase_key, user id); erase_key and
--                    subject_sealed (the user id sealed under that key, so compliance can prove "this pseudonym was
--                    person X" until the key is shredded) are set to NULL when the mapping is crypto-shredded
--                    (shredded_at). After that nothing, not even the database owner, can turn a pseudonym back into a
--                    person.
-- audit_redactions   the audit trail stays append-only and its hash chain stays linked: an erasure may rewrite only
--                    actor, entity_id and details of an entry (never seq, prev_hash, hash, ts, action, entity,
--                    request_id), and only inside the transaction of an erasure (app.erase_org) that wrote this ledger row
--                    first. The ledger row holds the SHA-256 of the redacted entry, so audit.Verify still detects a later
--                    edit of a redacted entry and keeps checking every link of the chain.
--
-- The application role can only read both tables: the erasure runs on the owner connection, like the purge.
-- Tenant isolation follows 202_rls_policies.sql. Down: backend/migrations/down/1330_person_erasure_down.sql.

CREATE TABLE IF NOT EXISTS person_erasures (
    org_id         TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    id             TEXT NOT NULL,
    pseudonym      TEXT NOT NULL CHECK (pseudonym ~ '^erased-[0-9a-f]{16}$'),
    requested_by   TEXT NOT NULL DEFAULT '',
    erased_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    erase_key      BYTEA,
    subject_sealed BYTEA,
    shred_after    TIMESTAMPTZ NOT NULL DEFAULT now(),
    shredded_at    TIMESTAMPTZ,
    summary        JSONB NOT NULL DEFAULT '{}'::jsonb,
    PRIMARY KEY (org_id, id),
    UNIQUE (org_id, pseudonym),
    CHECK ((shredded_at IS NULL) = (erase_key IS NOT NULL))
);
CREATE INDEX IF NOT EXISTS person_erasures_shred_idx ON person_erasures (shred_after) WHERE shredded_at IS NULL;

CREATE TABLE IF NOT EXISTS audit_redactions (
    org_id      TEXT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    seq         BIGINT NOT NULL,
    erasure_id  TEXT NOT NULL,
    digest      TEXT NOT NULL CHECK (digest ~ '^[0-9a-f]{64}$'),
    redacted_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (org_id, seq, erasure_id)
);

DO $$
DECLARE
    t TEXT;
BEGIN
    FOREACH t IN ARRAY ARRAY['person_erasures', 'audit_redactions']
    LOOP
        EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
        EXECUTE format('ALTER TABLE %I FORCE  ROW LEVEL SECURITY', t);
        EXECUTE format('DROP POLICY IF EXISTS tenant_isolation ON %I', t);
        EXECUTE format(
            'CREATE POLICY tenant_isolation ON %I
                 USING      (org_id = app_current_org())
                 WITH CHECK (org_id = app_current_org())', t);
    END LOOP;
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_user') THEN
        REVOKE ALL ON person_erasures, audit_redactions FROM app_user;
        GRANT SELECT ON person_erasures, audit_redactions TO app_user;
    END IF;
END
$$;

-- The ledger of redactions is itself append-only (a purge of the organization may remove it).
CREATE OR REPLACE FUNCTION audit_redactions_append_only() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'DELETE' AND (pg_trigger_depth() > 1 OR app_purging_org(OLD.org_id)) THEN
        RETURN OLD;
    END IF;
    RAISE EXCEPTION 'audit_redactions is append-only' USING ERRCODE = 'insufficient_privilege';
END
$$;
DROP TRIGGER IF EXISTS audit_redactions_no_change ON audit_redactions;
CREATE TRIGGER audit_redactions_no_change BEFORE UPDATE OR DELETE ON audit_redactions
    FOR EACH ROW EXECUTE FUNCTION audit_redactions_append_only();

-- True when the current transaction is the erasure of a person of organization org
-- (set_config('app.erase_org', org, true)). Only the owner connection of the erasure sets it.
CREATE OR REPLACE FUNCTION app_erasing_person(org TEXT) RETURNS BOOLEAN
LANGUAGE sql STABLE PARALLEL SAFE AS
$$ SELECT org IS NOT NULL AND org = NULLIF(current_setting('app.erase_org', true), '') $$;

-- Does an append-only table let this change through? A DELETE only for a cascade or the purge of the organization;
-- an UPDATE only inside a person's erasure and only when nothing but the listed attribution columns changes.
CREATE OR REPLACE FUNCTION immutable_change_allowed(op TEXT, org TEXT, old_row JSONB, new_row JSONB, redactable TEXT[]) RETURNS BOOLEAN
LANGUAGE sql STABLE AS
$$ SELECT CASE op
       WHEN 'DELETE' THEN pg_trigger_depth() > 1 OR app_purging_org(org)
       WHEN 'UPDATE' THEN app_erasing_person(org) AND (new_row - redactable) = (old_row - redactable)
       ELSE false END $$;

-- audit_logs: an UPDATE passes only for an erasure that already wrote the ledger row of this entry in this
-- transaction (redacted_at = now()), and only actor, entity_id and details may change: the hash and the link stay.
CREATE OR REPLACE FUNCTION audit_logs_append_only() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'DELETE' AND app_purging_org(OLD.org_id) THEN
        RETURN OLD; -- tenant purge (owner connection only: app_user has no DELETE on audit_logs)
    END IF;
    IF TG_OP = 'UPDATE' AND app_erasing_person(OLD.org_id)
       AND (to_jsonb(NEW) - ARRAY['actor', 'entity_id', 'details']) = (to_jsonb(OLD) - ARRAY['actor', 'entity_id', 'details'])
       AND (OLD.seq IS NULL -- an entry from before the chain existed has no hash to protect
            OR EXISTS (SELECT 1 FROM audit_redactions r WHERE r.org_id = OLD.org_id AND r.seq = OLD.seq AND r.redacted_at = now())) THEN
        RETURN NEW; -- person erasure: pseudonymized personal fields, hash chain untouched
    END IF;
    RAISE EXCEPTION 'audit_logs is append-only' USING ERRCODE = 'insufficient_privilege';
END
$$;

-- The versioned records keep their content forever; only who wrote them may be pseudonymized by an erasure.
CREATE OR REPLACE FUNCTION artifact_versions_append_only() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF immutable_change_allowed(TG_OP, OLD.org_id, to_jsonb(OLD), to_jsonb(NEW), ARRAY['author']) THEN
        RETURN CASE WHEN TG_OP = 'DELETE' THEN OLD ELSE NEW END;
    END IF;
    RAISE EXCEPTION 'artifact_versions is append-only' USING ERRCODE = 'insufficient_privilege';
END
$$;

CREATE OR REPLACE FUNCTION drive_versions_append_only() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF immutable_change_allowed(TG_OP, OLD.org_id, to_jsonb(OLD), to_jsonb(NEW), ARRAY['author']) THEN
        RETURN CASE WHEN TG_OP = 'DELETE' THEN OLD ELSE NEW END;
    END IF;
    RAISE EXCEPTION 'drive_versions is append-only' USING ERRCODE = 'insufficient_privilege';
END
$$;

CREATE OR REPLACE FUNCTION skill_versions_append_only() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF immutable_change_allowed(TG_OP, OLD.org_id, to_jsonb(OLD), to_jsonb(NEW), ARRAY['author']) THEN
        RETURN CASE WHEN TG_OP = 'DELETE' THEN OLD ELSE NEW END;
    END IF;
    RAISE EXCEPTION 'skill_versions is append-only' USING ERRCODE = 'insufficient_privilege';
END
$$;

-- agent_config_versions refuses UPDATE only (the retention deletes old versions).
CREATE OR REPLACE FUNCTION agent_config_versions_immutable() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF immutable_change_allowed('UPDATE', OLD.org_id, to_jsonb(OLD), to_jsonb(NEW), ARRAY['actor', 'actor_name']) THEN
        RETURN NEW;
    END IF;
    RAISE EXCEPTION 'agent_config_versions is append-only';
END
$$;
