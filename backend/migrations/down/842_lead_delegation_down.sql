-- Rollback of 842_lead_delegation.sql: the responsibles go back to what their role allows (nothing is delegated).
DROP TABLE IF EXISTS lead_delegation;
