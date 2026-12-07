package postgres

import (
	"context"
	"os"
	"testing"
	"time"

	"aiworkforce/backend/internal/positions"
)

// Migration 970: capacity, suggested specialty, autonomy ceiling, spend cap and the starting level and tone make the
// round trip; the database refuses a ceiling it does not know and a negative capacity; the migration is idempotent;
// and the down migration removes the columns but keeps the positions (an existing one is unlimited again after up).
func TestPositionLimitsPostgres(t *testing.T) {
	env := testStore(t)
	st := &PositionsStore{S: env.Store}
	ctx := context.Background()
	seedOrg(t, env.Store, "org-a")
	owner := env.owner(t)
	now := time.Now().UTC()
	p := positions.Position{ID: "pos_lim", OfficeID: "d-acct", Name: "Analista", Skills: []string{}, Library: []positions.Folder{}, Capacity: 3,
		SuggestedSpecialty: "data_analyst", AutonomyCeiling: "rules", SpendCapUSD: 12.5, DefaultLevel: "approve_each", DefaultTone: "mx",
		CreatedAt: now, UpdatedAt: now}
	if err := st.SavePositions(ctx, "org-a", []positions.Position{p}); err != nil {
		t.Fatal(err)
	}
	got, err := st.GetPosition(ctx, "org-a", p.ID)
	if err != nil || got.Capacity != 3 || got.SuggestedSpecialty != "data_analyst" || got.AutonomyCeiling != "rules" || got.SpendCapUSD != 12.5 ||
		got.DefaultLevel != "approve_each" || got.DefaultTone != "mx" {
		t.Fatalf("round trip = %+v %v", got, err)
	}
	// listing reads them too
	if ls, err := st.ListPositions(ctx, "org-a", "d-acct"); err != nil || len(ls) != 1 || ls[0].Capacity != 3 || ls[0].SpendCapUSD != 12.5 {
		t.Fatalf("list = %+v %v", ls, err)
	}
	// an update replaces them (clearing is possible)
	p.Capacity, p.AutonomyCeiling, p.SpendCapUSD, p.DefaultLevel, p.DefaultTone, p.SuggestedSpecialty = 0, "", 0, "", "", ""
	if err := st.SavePositions(ctx, "org-a", []positions.Position{p}); err != nil {
		t.Fatal(err)
	}
	if got, _ = st.GetPosition(ctx, "org-a", p.ID); got.Capacity != 0 || got.AutonomyCeiling != "" || got.SpendCapUSD != 0 || got.DefaultTone != "" || got.SuggestedSpecialty != "" {
		t.Fatalf("cleared = %+v", got)
	}
	bad := p
	bad.ID, bad.Name, bad.AutonomyCeiling = "pos_bad", "Mala", "todo"
	if err := st.SavePositions(ctx, "org-a", []positions.Position{bad}); err == nil {
		t.Fatal("the database accepted an unknown ceiling")
	}
	bad.AutonomyCeiling, bad.Capacity = "", -1
	if err := st.SavePositions(ctx, "org-a", []positions.Position{bad}); err == nil {
		t.Fatal("the database accepted a negative capacity")
	}

	up, err := migrationsFS.ReadFile("migrations/970_position_limits.sql")
	if err != nil {
		t.Fatal(err)
	}
	if _, err := owner.Exec(ctx, string(up)); err != nil {
		t.Fatalf("up again: %v", err)
	}
	down, err := os.ReadFile("../../../migrations/down/970_position_limits_down.sql")
	if err != nil {
		t.Fatal(err)
	}
	if _, err := owner.Exec(ctx, string(down)); err != nil {
		t.Fatalf("down: %v", err)
	}
	var cols int
	if err := owner.QueryRow(ctx, `SELECT count(*) FROM information_schema.columns WHERE table_schema = current_schema() AND table_name='office_positions'
		AND column_name IN ('capacity','suggested_specialty','autonomy_ceiling','spend_cap_usd','default_level','default_tone')`).Scan(&cols); err != nil || cols != 0 {
		t.Fatalf("down left %d columns (%v)", cols, err)
	}
	var rows int
	if err := owner.QueryRow(ctx, `SELECT count(*) FROM office_positions WHERE org_id='org-a'`).Scan(&rows); err != nil || rows != 1 {
		t.Fatalf("down must keep the positions: %d (%v)", rows, err)
	}
	if _, err := owner.Exec(ctx, string(up)); err != nil {
		t.Fatalf("up after down: %v", err)
	}
	var capacity int
	if err := owner.QueryRow(ctx, `SELECT capacity FROM office_positions WHERE org_id='org-a' AND id='pos_lim'`).Scan(&capacity); err != nil || capacity != 0 {
		t.Fatalf("an existing position is unlimited after the migration: %d (%v)", capacity, err)
	}
}
