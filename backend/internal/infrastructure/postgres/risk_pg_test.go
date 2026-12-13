package postgres

import (
	"context"
	"os"
	"testing"
	"time"

	"aiworkforce/backend/internal/controls"
	"aiworkforce/backend/internal/riskallow"
)

// Migrations 1340 and 1341: the write allowances and the stopped departments, per organization (RLS), and their down
// files drop what the up files made.
func TestWriteAllowancesAndOfficeStopsPg(t *testing.T) {
	env := testStore(t)
	ctx := context.Background()
	seedOrg(t, env.Store, "org-a")
	seedOrg(t, env.Store, "org-b")
	now := time.Now().UTC().Truncate(time.Second)

	al := &riskallow.PG{DB: env.Store}
	a := riskallow.Allowance{DeptID: "fin", Capability: "github/repo.issue_write", Allow: true, Reason: "tickets internos", SetBy: "cumplimiento", SetAt: now}
	if err := al.Put(ctx, "org-a", a); err != nil {
		t.Fatal(err)
	}
	a.Allow, a.Reason = false, "ya no"
	if err := al.Put(ctx, "org-a", a); err != nil { // the same key is replaced
		t.Fatal(err)
	}
	got, err := al.List(ctx, "org-a")
	if err != nil || len(got) != 1 || got[0].Allow || got[0].Reason != "ya no" {
		t.Fatalf("%+v %v", got, err)
	}
	if other, _ := al.List(ctx, "org-b"); len(other) != 0 {
		t.Fatalf("org-b sees the allowances of org-a: %+v", other)
	}
	if err := al.Put(ctx, "org-a", riskallow.Allowance{DeptID: "fin", Capability: "x/y", Allow: true, Reason: "  "}); err == nil {
		t.Fatal("an allowance without a reason must be refused by the database too")
	}
	if err := al.Delete(ctx, "org-a", "fin", "github/repo.issue_write"); err != nil {
		t.Fatal(err)
	}
	if got, _ := al.List(ctx, "org-a"); len(got) != 0 {
		t.Fatalf("%+v", got)
	}

	cs := &ConnStore{S: env.Store}
	if err := cs.PutOfficeStop(ctx, "org-a", controls.OfficeStop{OfficeID: "ap", Reason: "revisión", StoppedBy: "lider", StoppedAt: now}); err != nil {
		t.Fatal(err)
	}
	stops, err := cs.ListOfficeStops(ctx, "org-a")
	if err != nil || len(stops) != 1 || stops[0].OfficeID != "ap" || stops[0].Reason != "revisión" {
		t.Fatalf("%+v %v", stops, err)
	}
	if other, _ := cs.ListOfficeStops(ctx, "org-b"); len(other) != 0 {
		t.Fatalf("org-b sees the stops of org-a: %+v", other)
	}
	if err := cs.DeleteOfficeStop(ctx, "org-a", "ap"); err != nil {
		t.Fatal(err)
	}
	if stops, _ := cs.ListOfficeStops(ctx, "org-a"); len(stops) != 0 {
		t.Fatalf("%+v", stops)
	}

	owner := env.owner(t)
	for _, m := range []struct{ up, down, table string }{
		{"1340_write_allowances", "1340_write_allowances_down", "write_allowances"},
		{"1341_office_stops", "1341_office_stops_down", "office_stops"},
	} {
		down, err := os.ReadFile("../../../migrations/down/" + m.down + ".sql")
		if err != nil {
			t.Fatal(err)
		}
		if _, err := owner.Exec(ctx, string(down)); err != nil {
			t.Fatalf("%s: %v", m.down, err)
		}
		var reg *string
		_ = owner.QueryRow(ctx, `SELECT to_regclass('`+m.table+`')::text`).Scan(&reg)
		if reg != nil {
			t.Fatalf("%s left the table %s", m.down, *reg)
		}
		up, err := migrationsFS.ReadFile("migrations/" + m.up + ".sql")
		if err != nil {
			t.Fatal(err)
		}
		for i := 0; i < 2; i++ { // idempotent
			if _, err := owner.Exec(ctx, string(up)); err != nil {
				t.Fatalf("%s up after down (%d): %v", m.up, i, err)
			}
		}
		var forced bool
		_ = owner.QueryRow(ctx, `SELECT relforcerowsecurity FROM pg_class WHERE relname=$1`, m.table).Scan(&forced)
		if !forced {
			t.Errorf("%s: row level security is not forced after the up", m.table)
		}
	}
}
