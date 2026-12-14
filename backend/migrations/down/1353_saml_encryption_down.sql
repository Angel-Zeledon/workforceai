-- Rollback of 1353_saml_encryption.sql: encrypted assertions stop working and the metadata trust is forgotten.
ALTER TABLE org_saml_configs DROP COLUMN IF EXISTS sp_key_enc;
ALTER TABLE org_saml_configs DROP COLUMN IF EXISTS sp_key_prev_enc;
ALTER TABLE org_saml_configs DROP COLUMN IF EXISTS sp_cert_pem;
ALTER TABLE org_saml_configs DROP COLUMN IF EXISTS metadata_cert;
ALTER TABLE org_saml_configs DROP COLUMN IF EXISTS metadata_signed;
