-- Down of 1331_rls_profiles_setup.sql: member_profiles and org_setup go back to being readable without an organization.
DROP POLICY IF EXISTS tenant_isolation ON member_profiles;
DROP POLICY IF EXISTS tenant_isolation ON org_setup;
ALTER TABLE member_profiles NO FORCE ROW LEVEL SECURITY;
ALTER TABLE member_profiles DISABLE ROW LEVEL SECURITY;
ALTER TABLE org_setup NO FORCE ROW LEVEL SECURITY;
ALTER TABLE org_setup DISABLE ROW LEVEL SECURITY;
