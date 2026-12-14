package postgres

import (
	"context"
	"testing"
	"time"

	"aiworkforce/backend/internal/license"
)

// Migration 1600 and the license store (TEST_DATABASE_URL, see store_rls_test.go): the uploaded file round trips, the clock
// high-water mark only moves forward whatever is written, and the installation id is generated once and never changes.
func TestLicenseStorePostgres(t *testing.T) {
	env := testStore(t)
	ls := LicenseStore{S: env.Store}
	ctx := context.Background()

	if raw, err := ls.LoadLicense(ctx); err != nil || raw != nil {
		t.Fatalf("nothing uploaded yet: %v %v", raw, err)
	}
	if err := ls.SaveLicense(ctx, []byte(`{"a":1}`), "admin"); err != nil {
		t.Fatal(err)
	}
	if err := ls.SaveLicense(ctx, []byte(`{"a":2}`), "admin2"); err != nil {
		t.Fatal(err)
	}
	if raw, _ := ls.LoadLicense(ctx); string(raw) != `{"a":2}` {
		t.Fatalf("latest upload wins: %s", raw)
	}

	t1 := time.Date(2027, 5, 1, 10, 0, 0, 0, time.UTC)
	if err := ls.SetHighWater(ctx, t1); err != nil {
		t.Fatal(err)
	}
	if err := ls.SetHighWater(ctx, t1.AddDate(0, -3, 0)); err != nil { // someone sets the clock back and the product writes it
		t.Fatal(err)
	}
	if hw, _ := ls.HighWater(ctx); !hw.Equal(t1) {
		t.Fatalf("the high-water mark must never move back: %v", hw)
	}

	id1, err := ls.InstallID(ctx)
	if err != nil || len(id1) < 10 {
		t.Fatalf("install id: %q %v", id1, err)
	}
	if id2, _ := ls.InstallID(ctx); id2 != id1 {
		t.Fatalf("the installation id must be stable: %q vs %q", id1, id2)
	}
	// SetHighWater after the id exists must keep it
	_ = ls.SetHighWater(ctx, t1.AddDate(0, 1, 0))
	if id3, _ := ls.InstallID(ctx); id3 != id1 {
		t.Fatal("installation id changed")
	}

	// end to end with the manager: a forged row in the database grants nothing
	m := &license.Manager{Mode: license.ModeOnPrem, Store: ls, Keys: license.KeySet{}, Now: func() time.Time { return t1 }}
	_ = ls.SaveLicense(ctx, []byte(`{"format":"wfai-license-v1","kid":"x","payload":"e30","sig":"AA"}`), "attacker")
	if st := m.Refresh(ctx); !st.ReadOnly {
		t.Fatalf("a forged row must leave the product read-only: %+v", st)
	}
}
