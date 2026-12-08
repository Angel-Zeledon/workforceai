package postgres

import (
	"context"
	"os"
	"testing"
	"time"

	"aiworkforce/backend/internal/deptdefaults"
)

// Migrations 945 and 946: the own values of an agent and the rules of a department make the round trip, are isolated
// per organization, the database refuses what it does not know, both migrations are idempotent and their down
// migrations drop the tables.
func TestOverridesAndDeptDefaultsPostgres(t *testing.T) {
	env := testStore(t)
	ctx := context.Background()
	seedOrg(t, env.Store, "org-a")
	seedOrg(t, env.Store, "org-b")
	owner := env.owner(t)
	ov := &OverridesStore{S: env.Store}

	set, err := ov.Of(ctx, "org-a", "legal")
	if err != nil || len(set) != 0 {
		t.Fatalf("empty = %v %v", set, err)
	}
	if err := ov.Set(ctx, "org-a", "legal", "tone", "u1"); err != nil {
		t.Fatal(err)
	}
	if err := ov.Set(ctx, "org-a", "legal", "tone", "u2"); err != nil { // again: replaces, one row
		t.Fatal(err)
	}
	if err := ov.Set(ctx, "org-a", "legal", "autonomy_level", "u1"); err != nil {
		t.Fatal(err)
	}
	if set, _ = ov.Of(ctx, "org-a", "legal"); !set["tone"] || !set["autonomy_level"] || len(set) != 2 {
		t.Fatalf("own = %v", set)
	}
	if set, _ = ov.Of(ctx, "org-b", "legal"); len(set) != 0 {
		t.Fatalf("another organization sees %v", set)
	}
	if err := ov.Set(ctx, "org-a", "legal", "creativity", "u1"); err == nil {
		t.Fatal("the database accepted a setting that has no own value")
	}
	if err := ov.Clear(ctx, "org-a", "legal", "tone"); err != nil {
		t.Fatal(err)
	}
	if set, _ = ov.Of(ctx, "org-a", "legal"); set["tone"] || !set["autonomy_level"] {
		t.Fatalf("after clearing = %v", set)
	}

	dd := &DeptDefaultsStore{S: env.Store}
	if d, err := dd.Get(ctx, "org-a", "d-legal"); err != nil || !d.IsZero() || d.OfficeID != "d-legal" {
		t.Fatalf("no rules = %+v %v", d, err)
	}
	now := time.Now().UTC().Truncate(time.Millisecond)
	want := deptdefaults.Defaults{OfficeID: "d-legal", DefaultLevel: "approve_each", SpendCapUSD: 25.5, NothingLeaves: true, UpdatedBy: "u1", UpdatedAt: now}
	if err := dd.Put(ctx, "org-a", want); err != nil {
		t.Fatal(err)
	}
	got, err := dd.Get(ctx, "org-a", "d-legal")
	if err != nil || got.DefaultLevel != "approve_each" || got.SpendCapUSD != 25.5 || !got.NothingLeaves || got.UpdatedBy != "u1" {
		t.Fatalf("round trip = %+v %v", got, err)
	}
	want.NothingLeaves, want.DefaultLevel = false, ""
	if err := dd.Put(ctx, "org-a", want); err != nil {
		t.Fatal(err)
	}
	if got, _ = dd.Get(ctx, "org-a", "d-legal"); got.NothingLeaves || got.DefaultLevel != "" {
		t.Fatalf("cleared = %+v", got)
	}
	if got, _ = dd.Get(ctx, "org-b", "d-legal"); !got.IsZero() {
		t.Fatalf("another organization sees %+v", got)
	}
	bad := want
	bad.DefaultLevel = "todo"
	if err := dd.Put(ctx, "org-a", bad); err == nil {
		t.Fatal("the database accepted an unknown level")
	}

	for _, f := range []string{"945_agent_overrides", "946_office_defaults"} {
		up, err := migrationsFS.ReadFile("migrations/" + f + ".sql")
		if err != nil {
			t.Fatal(err)
		}
		if _, err := owner.Exec(ctx, string(up)); err != nil {
			t.Fatalf("%s up again: %v", f, err)
		}
	}
	if set, _ = ov.Of(ctx, "org-a", "legal"); !set["autonomy_level"] {
		t.Fatal("running the migration again must keep the data")
	}
	for _, f := range []string{"945_agent_overrides", "946_office_defaults"} {
		down, err := os.ReadFile("../../../migrations/down/" + f + "_down.sql")
		if err != nil {
			t.Fatal(err)
		}
		if _, err := owner.Exec(ctx, string(down)); err != nil {
			t.Fatalf("%s down: %v", f, err)
		}
	}
	var n int
	if err := owner.QueryRow(ctx, `SELECT count(*) FROM information_schema.tables WHERE table_name IN ('agent_overrides','office_defaults')`).Scan(&n); err != nil || n != 0 {
		t.Fatalf("tables after down = %d %v", n, err)
	}
}
