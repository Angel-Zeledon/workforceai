-- Down of 1332_immutable_versions.sql: the version histories and the promotions can be rewritten again by the application.
DROP TRIGGER IF EXISTS agent_profile_versions_append_only ON agent_profile_versions;
DROP TRIGGER IF EXISTS house_rules_versions_append_only ON house_rules_versions;
DROP TRIGGER IF EXISTS project_template_versions_append_only ON project_template_versions;
DROP TRIGGER IF EXISTS chargeback_log_append_only ON chargeback_log;
DROP TRIGGER IF EXISTS agent_promotions_append_only ON agent_promotions;
DROP FUNCTION IF EXISTS immutable_versions_guard();
DROP FUNCTION IF EXISTS agent_promotions_guard();
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_user') THEN
        GRANT UPDATE, DELETE ON agent_profile_versions, house_rules_versions, project_template_versions, chargeback_log TO app_user;
        GRANT UPDATE ON agent_promotions TO app_user;
    END IF;
END
$$;
