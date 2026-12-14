-- Rollback of 1350_saml_sso.sql: the SAML setup of every organization is lost (the OIDC setup is untouched).
DELETE FROM sso_pending WHERE kind = 'saml_assertion';
ALTER TABLE sso_pending DROP CONSTRAINT IF EXISTS sso_pending_kind_check;
ALTER TABLE sso_pending ADD CONSTRAINT sso_pending_kind_check CHECK (kind IN ('state', 'exchange'));
DROP TABLE IF EXISTS org_saml_configs;
