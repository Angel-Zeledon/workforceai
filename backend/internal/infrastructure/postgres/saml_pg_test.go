package postgres

import (
	"context"
	"testing"
	"time"

	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/sso"
)

// Integration test of migration 1350 (TEST_DATABASE_URL, see store_rls_test.go): the SAML setup round trips, stays inside
// its organization, and an assertion id can be claimed exactly once.
func TestSAMLStorePostgres(t *testing.T) {
	env := testStore(t)
	st := sso.NewPGStore(env.Store.Pool())
	seedOrg(t, env.Store, "org-a")
	seedOrg(t, env.Store, "org-b")
	ctx := context.Background()
	now := time.Now().UTC().Truncate(time.Microsecond)

	if _, err := st.GetSAML(ctx, "org-a"); err != sso.ErrNotFound {
		t.Fatalf("no setup yet = %v", err)
	}
	c := sso.SAMLConfig{OrgID: "org-a", Enabled: true, IdPEntityID: "https://idp/e", IdPMetadata: []byte("<m/>"), EmailAttr: "mail",
		DepartmentAttr: "dept", DefaultRole: auth.RoleMember, JIT: true, AllowIDPInitiated: true, UpdatedBy: "admin", UpdatedAt: now}
	if err := st.PutSAML(ctx, c); err != nil {
		t.Fatal(err)
	}
	got, err := st.GetSAML(ctx, "org-a")
	if err != nil || !got.Enabled || got.IdPEntityID != "https://idp/e" || string(got.IdPMetadata) != "<m/>" || got.EmailAttr != "mail" ||
		got.DepartmentAttr != "dept" || !got.JIT || !got.AllowIDPInitiated || got.DefaultRole != auth.RoleMember {
		t.Fatalf("round trip = %+v %v", got, err)
	}
	c.Enabled = false
	if err := st.PutSAML(ctx, c); err != nil {
		t.Fatal(err)
	}
	if got, _ := st.GetSAML(ctx, "org-a"); got.Enabled {
		t.Fatal("upsert kept enabled")
	}
	if _, err := st.GetSAML(ctx, "org-b"); err != sso.ErrNotFound {
		t.Fatalf("org-b sees org-a's setup: %v", err)
	}
	// An owner can never be the default role (the database refuses it as the service does).
	c.OrgID, c.DefaultRole = "org-b", auth.RoleOwner
	if err := st.PutSAML(ctx, c); err == nil {
		t.Fatal("owner default role stored")
	}

	// Replay protection: the first claim wins, the second loses, an expired record can be claimed again.
	if ok, err := st.ClaimOnce(ctx, sso.KindAssertion, "h1", "org-a", now, now.Add(time.Hour)); err != nil || !ok {
		t.Fatalf("first claim = %v %v", ok, err)
	}
	if ok, err := st.ClaimOnce(ctx, sso.KindAssertion, "h1", "org-a", now, now.Add(time.Hour)); err != nil || ok {
		t.Fatalf("second claim = %v %v", ok, err)
	}
	if ok, err := st.ClaimOnce(ctx, sso.KindAssertion, "h1", "org-a", now.Add(2*time.Hour), now.Add(3*time.Hour)); err != nil || !ok {
		t.Fatalf("claim after expiry = %v %v", ok, err)
	}
	if err := st.DeleteSAML(ctx, "org-a"); err != nil {
		t.Fatal(err)
	}
	if _, err := st.GetSAML(ctx, "org-a"); err != sso.ErrNotFound {
		t.Fatalf("delete kept it: %v", err)
	}
}
