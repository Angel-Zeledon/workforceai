package postgres

import (
	"context"
	"testing"
	"time"

	"aiworkforce/backend/internal/piimode"
)

// Integration test of migration 1180 (TEST_DATABASE_URL, see store_rls_test.go): one row per department that is
// overwritten by the next change, organizations do not mix, and the database refuses an unknown mode.
func TestPIIModesPostgres(t *testing.T) {
	env := testStore(t)
	st := env.Store.PIIModes()
	ctx := context.Background()
	seedOrg(t, env.Store, "org-a")
	seedOrg(t, env.Store, "org-b")
	now := time.Now().UTC().Truncate(time.Microsecond)

	if _, found, err := st.Get(ctx, "org-a", "of-nomina"); err != nil || found {
		t.Fatalf("nothing stored yet = %v %v", found, err)
	}
	if err := st.Put(ctx, "org-a", piimode.Setting{OfficeID: "of-nomina", Mode: "allow", UpdatedBy: "u-it", UpdatedAt: now}); err != nil {
		t.Fatal(err)
	}
	got, found, err := st.Get(ctx, "org-a", "of-nomina")
	if err != nil || !found || got.Mode != "allow" || got.UpdatedBy != "u-it" || !got.UpdatedAt.Equal(now) {
		t.Fatalf("stored = %+v %v %v", got, found, err)
	}
	later := now.Add(time.Hour)
	if err := st.Put(ctx, "org-a", piimode.Setting{OfficeID: "of-nomina", Mode: "strict", UpdatedBy: "u-cumpl", UpdatedAt: later}); err != nil {
		t.Fatal(err)
	}
	got, _, _ = st.Get(ctx, "org-a", "of-nomina")
	if got.Mode != "strict" || got.UpdatedBy != "u-cumpl" || !got.UpdatedAt.Equal(later) {
		t.Fatalf("overwritten = %+v", got)
	}
	if _, found, _ := st.Get(ctx, "org-b", "of-nomina"); found {
		t.Fatal("another organization saw the setting")
	}
	if err := st.Put(ctx, "org-a", piimode.Setting{OfficeID: "of-x", Mode: "off", UpdatedAt: now}); err == nil {
		t.Fatal("the database accepted an unknown mode")
	}
}
