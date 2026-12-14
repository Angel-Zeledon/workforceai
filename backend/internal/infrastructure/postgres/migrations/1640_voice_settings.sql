-- What a company decides about voice (Ajustes › Voz): whether the voice button and the voice mode exist, whether the interface
-- assistant (go to a screen, fill fields by voice or text) is on, and whether answers may be read aloud by the platform's
-- voice (a speech provider chosen by the department's data policy) instead of only the browser's own, on-device voice.
-- One row per organization; no row = voice and interface control on, platform voice off. Nothing about audio or transcripts
-- is kept anywhere: this table holds only the three switches.
-- Additive and idempotent. Tenant isolation as in 840_academy.sql.
-- Down: backend/migrations/down/1640_voice_settings_down.sql.

CREATE TABLE IF NOT EXISTS org_voice_settings (
    org_id        TEXT PRIMARY KEY REFERENCES organizations(id) ON DELETE CASCADE,
    enabled       BOOLEAN NOT NULL DEFAULT TRUE,
    ui_control    BOOLEAN NOT NULL DEFAULT TRUE,
    server_speech BOOLEAN NOT NULL DEFAULT FALSE,
    updated_by    TEXT NOT NULL DEFAULT '',
    updated_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);

ALTER TABLE org_voice_settings ENABLE ROW LEVEL SECURITY;
ALTER TABLE org_voice_settings FORCE  ROW LEVEL SECURITY;
DROP POLICY IF EXISTS tenant_isolation ON org_voice_settings;
CREATE POLICY tenant_isolation ON org_voice_settings
    USING      (org_id = app_current_org())
    WITH CHECK (org_id = app_current_org());

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_user') THEN
        GRANT SELECT, INSERT, UPDATE ON org_voice_settings TO app_user;
        REVOKE DELETE ON org_voice_settings FROM app_user;
    END IF;
END
$$;
