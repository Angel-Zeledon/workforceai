-- Row-level security for the two organization tables that were left outside it (809_team_signup.sql): the member
-- profiles and the first-run setup of an organization. Every access to them names one organization, so the auth store
-- now reads and writes them inside an organization-bound transaction (auth.WithOrgTx) and the database refuses any
-- other row even when a predicate is wrong.
--
-- The rest of the tables with org_id and without RLS (memberships, refresh_tokens, scim_tokens, verified_domains,
-- sso_pending, holding_companies) are looked up BEFORE the organization is known (log-in, session refresh, SCIM bearer
-- token, single sign-on by e-mail domain) or across the companies of a group: they stay in tenantdata.NoRLSTables, each
-- with its reason, and a Postgres test fails if a table is left out of both places.
-- Idempotent. Down: backend/migrations/down/1331_rls_profiles_setup_down.sql.

DO $$
DECLARE
    t TEXT;
BEGIN
    FOREACH t IN ARRAY ARRAY['member_profiles', 'org_setup']
    LOOP
        EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
        EXECUTE format('ALTER TABLE %I FORCE  ROW LEVEL SECURITY', t);
        EXECUTE format('DROP POLICY IF EXISTS tenant_isolation ON %I', t);
        EXECUTE format(
            'CREATE POLICY tenant_isolation ON %I
                 USING      (org_id = app_current_org())
                 WITH CHECK (org_id = app_current_org())', t);
    END LOOP;
END
$$;
