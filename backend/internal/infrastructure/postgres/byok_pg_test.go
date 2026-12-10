package postgres

import (
	"context"
	"testing"

	"aiworkforce/backend/internal/byok"
)

// Integration test of migration 1282: the wrapped key survives, only the status can change afterwards (a company cannot swap its
// key under sealed data by writing the row again), organizations do not mix.
func TestBYOKPostgres(t *testing.T) {
	env := testStore(t)
	st := env.Store.BYOK()
	ctx := context.Background()
	seedOrg(t, env.Store, "org-a")
	seedOrg(t, env.Store, "org-b")

	k := byok.NewLocalKMS()
	k.CreateKey("cmk-1")
	m := &byok.Manager{Store: st, KMS: map[string]byok.KMS{"local": k}}
	if _, found, err := st.Get(ctx, "org-a"); err != nil || found {
		t.Fatalf("nothing yet = %v %v", found, err)
	}
	if _, err := m.Enable(ctx, "org-a", "u-ti", "local", "cmk-1"); err != nil {
		t.Fatal(err)
	}
	sealed, err := m.Seal(ctx, "org-a", "a", []byte("hello"))
	if err != nil {
		t.Fatal(err)
	}
	c, found, err := st.Get(ctx, "org-a")
	if err != nil || !found || c.Status != "active" || c.EnabledBy != "u-ti" || len(c.Wrapped) == 0 {
		t.Fatalf("stored = %+v %v %v", c, found, err)
	}
	if _, found, _ := st.Get(ctx, "org-b"); found {
		t.Fatal("another organization saw the key")
	}
	// a second writer cannot swap the key: the upsert only moves the status
	evil := c
	evil.KeyRef, evil.Wrapped = "cmk-evil", []byte("junk")
	if err := st.Put(ctx, evil); err != nil {
		t.Fatal(err)
	}
	if got, _, _ := st.Get(ctx, "org-a"); got.KeyRef != "cmk-1" || string(got.Wrapped) == "junk" {
		t.Fatalf("the key was swapped: %+v", got)
	}
	if _, err := m.Revoke(ctx, "org-a", "u-ti", "exit"); err != nil {
		t.Fatal(err)
	}
	got, _, _ := st.Get(ctx, "org-a")
	if got.Status != "revoked" || got.RevokedBy != "u-ti" || got.RevokedAt == nil || got.RevokeNote != "exit" {
		t.Fatalf("revoked = %+v", got)
	}
	if _, err := m.Open(ctx, "org-a", "a", sealed); err == nil {
		t.Fatal("a revoked company opened its data")
	}
	if _, err := m.Restore(ctx, "org-a", "u-ti"); err != nil {
		t.Fatal(err)
	}
	if b, err := m.Open(ctx, "org-a", "a", sealed); err != nil || string(b) != "hello" {
		t.Fatalf("after the restore = %q %v", b, err)
	}
}
