-- SAML: the service provider's encryption key (so the identity provider may send encrypted assertions) and the trust placed
-- in the identity provider's metadata (internal/sso). Idempotent.
-- sp_key_enc / sp_key_prev_enc are RSA private keys sealed with the vault under the organization's data key (purpose
-- "saml:sp-key"); the previous key is kept while the provider still encrypts to the old certificate. The certificates are public.
-- metadata_cert is the PEM the administrator pinned to verify the metadata signature; metadata_signed says the stored
-- metadata passed that check when it was loaded.
ALTER TABLE org_saml_configs ADD COLUMN IF NOT EXISTS sp_key_enc        BYTEA;
ALTER TABLE org_saml_configs ADD COLUMN IF NOT EXISTS sp_key_prev_enc   BYTEA;
ALTER TABLE org_saml_configs ADD COLUMN IF NOT EXISTS sp_cert_pem       TEXT    NOT NULL DEFAULT '';
ALTER TABLE org_saml_configs ADD COLUMN IF NOT EXISTS metadata_cert     TEXT    NOT NULL DEFAULT '';
ALTER TABLE org_saml_configs ADD COLUMN IF NOT EXISTS metadata_signed   BOOLEAN NOT NULL DEFAULT false;
