package postgres

import (
	"context"
	"slices"
	"testing"
	"time"

	"aiworkforce/backend/internal/dataguard"
)

// Integration test of migration 1280 (TEST_DATABASE_URL, see store_rls_test.go).
func TestDataGuardPostgres(t *testing.T) {
	env := testStore(t)
	st := env.Store.DataGuard()
	ctx := context.Background()
	seedOrg(t, env.Store, "org-a")
	seedOrg(t, env.Store, "org-b")
	now := time.Now().UTC().Truncate(time.Microsecond)

	if _, found, err := st.Org(ctx, "org-a"); err != nil || found {
		t.Fatalf("nothing stored yet = %v %v", found, err)
	}
	in := dataguard.OrgSettings{ZeroRetention: true, ZDRAttested: []string{"anthropic"}, ZDRAttestedBy: "u-cumpl", ZDRAttestedAt: &now,
		HomeRegion: "eu", AllowedRegions: []string{"eu", "uk"}, ProviderRegions: map[string]string{"anthropic": "eu"}, UpdatedBy: "u-cumpl", UpdatedAt: &now}
	if err := st.PutOrg(ctx, "org-a", in); err != nil {
		t.Fatal(err)
	}
	got, found, err := st.Org(ctx, "org-a")
	if err != nil || !found || !got.ZeroRetention || !slices.Equal(got.ZDRAttested, []string{"anthropic"}) || got.ZDRAttestedBy != "u-cumpl" ||
		got.ZDRAttestedAt == nil || !got.ZDRAttestedAt.Equal(now) || got.HomeRegion != "eu" || !slices.Equal(got.AllowedRegions, []string{"eu", "uk"}) ||
		got.ProviderRegions["anthropic"] != "eu" {
		t.Fatalf("stored = %+v %v %v", got, found, err)
	}
	in.ZeroRetention, in.ZDRAttested, in.ZDRAttestedAt = false, nil, nil
	if err := st.PutOrg(ctx, "org-a", in); err != nil {
		t.Fatal(err)
	}
	if got, _, _ = st.Org(ctx, "org-a"); got.ZeroRetention || len(got.ZDRAttested) != 0 || got.ZDRAttestedAt != nil {
		t.Fatalf("overwritten = %+v", got)
	}
	if _, found, _ := st.Org(ctx, "org-b"); found {
		t.Fatal("another organization saw the settings")
	}
	bad := in
	bad.HomeRegion = "Mars!"
	if err := st.PutOrg(ctx, "org-a", bad); err == nil {
		t.Fatal("the database accepted a malformed region")
	}

	if err := st.PutOffice(ctx, "org-a", dataguard.OfficeRule{OfficeID: "d-ap", ZeroRetention: true, UpdatedBy: "u", UpdatedAt: now}); err != nil {
		t.Fatal(err)
	}
	if err := st.PutOffice(ctx, "org-a", dataguard.OfficeRule{OfficeID: "d-ap", ZeroRetention: false, UpdatedBy: "u2", UpdatedAt: now.Add(time.Hour)}); err != nil {
		t.Fatal(err)
	}
	r, found, err := st.Office(ctx, "org-a", "d-ap")
	if err != nil || !found || r.ZeroRetention || r.UpdatedBy != "u2" {
		t.Fatalf("office rule = %+v %v %v", r, found, err)
	}
	st.PutOffice(ctx, "org-a", dataguard.OfficeRule{OfficeID: "d-fin", ZeroRetention: true, UpdatedAt: now})
	if rows, _ := st.Offices(ctx, "org-a"); len(rows) != 2 {
		t.Fatalf("office rules = %+v", rows)
	}
	if rows, _ := st.Offices(ctx, "org-b"); len(rows) != 0 {
		t.Fatalf("another organization saw the office rules: %+v", rows)
	}
}
