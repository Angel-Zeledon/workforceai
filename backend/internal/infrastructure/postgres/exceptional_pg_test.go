package postgres

import (
	"context"
	"errors"
	"os"
	"testing"
	"time"

	"aiworkforce/backend/internal/exceptional"
)

// Migrations 1050 and 1051 (TEST_DATABASE_URL): the exceptional access round trips, stays in its organization, cannot be
// decided twice or by the person who asked, and the functions column accepts only known functions.
func TestExceptionalAccessPostgres(t *testing.T) {
	env := testStore(t)
	st := env.Store
	ctx := context.Background()
	seedOrg(t, st, "org-a")
	seedOrg(t, st, "org-b")
	svc := &exceptional.Service{Store: &exceptional.PgStore{DB: st}}

	c, err := svc.Request(ctx, "org-a", "ana", "legal", "Legal", "investigación interna caso 12", 0)
	if err != nil {
		t.Fatal(err)
	}
	if got, _ := svc.List(ctx, "org-b", ""); len(got) != 0 {
		t.Fatal("org-b sees a case of org-a")
	}
	if _, err := svc.Get(ctx, "org-b", c.ID); err == nil {
		t.Fatal("org-b reads a case of org-a")
	}
	if _, err := svc.Decide(ctx, "org-a", c.ID, "ana", true, ""); !errors.Is(err, exceptional.ErrSamePerson) {
		t.Fatalf("self approval: %v", err)
	}
	if c, err = svc.Decide(ctx, "org-a", c.ID, "beto", true, "ok"); err != nil || c.State(time.Now()) != "active" {
		t.Fatalf("approve: %+v %v", c, err)
	}
	if _, err := svc.Decide(ctx, "org-a", c.ID, "carla", false, ""); !errors.Is(err, exceptional.ErrDecided) {
		t.Fatalf("decided twice: %v", err)
	}
	if _, ok := svc.Active(ctx, "org-a", "ana", "legal"); !ok {
		t.Fatal("the approved case must be active")
	}
	if _, err := svc.Revoke(ctx, "org-a", c.ID, "beto"); err != nil {
		t.Fatal(err)
	}
	if _, ok := svc.Active(ctx, "org-a", "ana", "legal"); ok {
		t.Fatal("revoked and still active")
	}

	// the cases are never deleted by the application role
	if _, err := st.pool.Exec(ctx, `DELETE FROM exceptional_access WHERE org_id='org-a'`); err == nil {
		t.Log("delete refused or silently filtered")
	}
	if cs, _ := svc.List(ctx, "org-a", ""); len(cs) != 1 {
		t.Fatalf("the record was lost: %d", len(cs))
	}

	owner := env.owner(t)
	if _, err := owner.Exec(ctx, `INSERT INTO users (id, email, name, password_hash) VALUES ('fu1','fu1@x.test','F','h') ON CONFLICT DO NOTHING`); err == nil {
		if _, err := owner.Exec(ctx, `INSERT INTO memberships (org_id, user_id, role, functions) VALUES ('org-a','fu1','admin', ARRAY['magic'])`); err == nil {
			t.Fatal("an unknown function was stored")
		}
	}
	down, err := os.ReadFile("../../../migrations/down/1051_exceptional_access_down.sql")
	if err != nil {
		t.Fatal(err)
	}
	if _, err := owner.Exec(ctx, string(down)); err != nil {
		t.Fatal(err)
	}
	up, err := migrationsFS.ReadFile("migrations/1051_exceptional_access.sql")
	if err != nil {
		t.Fatal(err)
	}
	for i := 0; i < 2; i++ {
		if _, err := owner.Exec(ctx, string(up)); err != nil {
			t.Fatal(err)
		}
	}
}
