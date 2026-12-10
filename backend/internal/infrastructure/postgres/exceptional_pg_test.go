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
	if _, err := svc.Decide(ctx, "org-a", c.ID, "ana", exceptional.RoleLeader, true, ""); !errors.Is(err, exceptional.ErrSamePerson) {
		t.Fatalf("self approval: %v", err)
	}
	if c, err = svc.Decide(ctx, "org-a", c.ID, "beto", exceptional.RoleLeader, true, "ok"); err != nil || c.State(time.Now()) != "active" {
		t.Fatalf("approve: %+v %v", c, err)
	}
	if _, err := svc.Decide(ctx, "org-a", c.ID, "carla", exceptional.RoleLeader, false, ""); !errors.Is(err, exceptional.ErrDecided) {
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
	for _, f := range []string{"migrations/1051_exceptional_access.sql", "migrations/1300_exceptional_kinds.sql"} {
		up, err := migrationsFS.ReadFile(f)
		if err != nil {
			t.Fatal(err)
		}
		for i := 0; i < 2; i++ { // idempotent
			if _, err := owner.Exec(ctx, string(up)); err != nil {
				t.Fatalf("%s: %v", f, err)
			}
		}
	}
	down2, err := os.ReadFile("../../../migrations/down/1300_exceptional_kinds_down.sql")
	if err != nil {
		t.Fatal(err)
	}
	if _, err := owner.Exec(ctx, string(down2)); err != nil {
		t.Fatal(err)
	}
}

// Migration 1300 (TEST_DATABASE_URL): an investigation needs two different people, the second approval starts the clock,
// two people approving at the same moment cannot overwrite each other, a confidential case needs its legal basis (the
// database refuses it otherwise) and the approvals round trip.
func TestExceptionalInvestigationPostgres(t *testing.T) {
	env := testStore(t)
	st := env.Store
	ctx := context.Background()
	seedOrg(t, st, "org-a")
	seedOrg(t, st, "org-b")
	svc := &exceptional.Service{Store: &exceptional.PgStore{DB: st}}
	in := exceptional.Input{By: "ana", OfficeID: "rrhh", OfficeName: "RR. HH.", Reason: "denuncia interna número 7", Kind: exceptional.KindInvestigation,
		Confidential: true, LegalBasis: "requerimiento judicial 55/2026", Hours: 24}
	c, err := svc.Open(ctx, "org-a", in)
	if err != nil {
		t.Fatal(err)
	}
	got, err := svc.Get(ctx, "org-a", c.ID)
	if err != nil || got.Kind != exceptional.KindInvestigation || !got.Confidential || got.LegalBasis == "" || got.Mode != "read" || len(got.Approvals) != 0 {
		t.Fatalf("round trip: %+v %v", got, err)
	}
	if _, err := svc.Get(ctx, "org-b", c.ID); err == nil {
		t.Fatal("org-b reads an investigation of org-a")
	}
	if c, err = svc.Decide(ctx, "org-a", c.ID, "beto", exceptional.RoleCompliance, true, "uno"); err != nil || c.State(time.Now()) != "pending" || len(c.Approvals) != 1 {
		t.Fatalf("first approval: %+v %v", c, err)
	}
	if _, err := svc.Decide(ctx, "org-a", c.ID, "beto", exceptional.RoleCompliance, true, "otra vez"); !errors.Is(err, exceptional.ErrSamePerson) {
		t.Fatalf("the same person approved twice: %v", err)
	}
	// a stale copy (read before beto approved) cannot overwrite his approval: the store refuses it
	stale := c
	stale.Approvals = nil
	stale.Status = exceptional.StatusApproved
	if err := (&exceptional.PgStore{DB: st}).Decide(ctx, "org-a", stale, 0); !errors.Is(err, exceptional.ErrDecided) {
		t.Fatalf("a stale decision overwrote an approval: %v", err)
	}
	if c, err = svc.Decide(ctx, "org-a", c.ID, "carla", exceptional.RoleCompliance, true, "dos"); err != nil || c.State(time.Now()) != "active" || len(c.Approvals) != 2 {
		t.Fatalf("second approval: %+v %v", c, err)
	}
	if got, _ = svc.Get(ctx, "org-a", c.ID); len(got.Approvals) != 2 || got.Approvals[0].By != "beto" || got.Approvals[1].By != "carla" || got.ExpiresAt == nil {
		t.Fatalf("approvals not stored: %+v", got)
	}
	// the database itself refuses a confidential case without a legal basis, and a mode that is not read
	owner := env.owner(t)
	if _, err := owner.Exec(ctx, `UPDATE exceptional_access SET legal_basis='' WHERE org_id='org-a' AND id=$1`, c.ID); err == nil {
		t.Fatal("a confidential case lost its legal basis")
	}
	if _, err := owner.Exec(ctx, `UPDATE exceptional_access SET mode='write' WHERE org_id='org-a' AND id=$1`, c.ID); err == nil {
		t.Fatal("an access that is not read-only was stored")
	}
	if _, err := owner.Exec(ctx, `UPDATE exceptional_access SET kind='standard' WHERE org_id='org-a' AND id=$1`, c.ID); err == nil {
		t.Fatal("a standard case was stored as confidential")
	}
}

// Migration 1050 keeps exactly what administrators had: business and platform; compliance only for the delegates of the
// old delegation; finance for nobody.
func TestMemberFunctionsMigrationKeepsAccess(t *testing.T) {
	env := testStore(t)
	st := env.Store
	ctx := context.Background()
	seedOrg(t, st, "org-a")
	owner := env.owner(t)
	exec := func(sql string, args ...any) {
		t.Helper()
		if _, err := owner.Exec(ctx, sql, args...); err != nil {
			t.Fatalf("%s: %v", sql, err)
		}
	}
	for _, u := range []string{"adm1", "adm2", "mem1"} {
		exec(`INSERT INTO users (id, email, name, password_hash) VALUES ($1, $1 || '@x.test', $1, 'h')`, u)
	}
	exec(`INSERT INTO memberships (org_id, user_id, role) VALUES ('org-a','adm1','admin'), ('org-a','adm2','admin'), ('org-a','mem1','member')`)
	exec(`INSERT INTO compliance_delegates (org_id, user_id) VALUES ('org-a','adm2')`)
	up, err := migrationsFS.ReadFile("migrations/1050_member_functions.sql")
	if err != nil {
		t.Fatal(err)
	}
	exec(`UPDATE memberships SET functions = NULL`)
	exec(string(up))
	fns := func(u string) string {
		var s *string
		if err := owner.QueryRow(ctx, `SELECT array_to_string(functions, ',') FROM memberships WHERE org_id='org-a' AND user_id=$1`, u).Scan(&s); err != nil {
			t.Fatal(err)
		}
		if s == nil {
			return "NULL"
		}
		return *s
	}
	if got := fns("adm1"); got != "business,platform" {
		t.Fatalf("an administrator keeps business and platform only: %s", got)
	}
	if got := fns("adm2"); got != "business,platform,compliance" {
		t.Fatalf("a compliance delegate keeps compliance: %s", got)
	}
	if got := fns("mem1"); got != "NULL" {
		t.Fatalf("a member has no functions: %s", got)
	}
}
